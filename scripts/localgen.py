#!/usr/bin/env python3
"""Generate a shot's plate with an open-weights video model on your own machine.

Reads a handoff pack (handoff/<shot>/handoff.json from `handoff_pack`), checks
every file it uses against the manifest's SHA-256, builds the request for a
local runner and writes the clip to gen/<shot>_<tag>.mp4 with a sidecar JSON
(runner, model, prompt, seed, command, timing, hash). Bring it back with
`plate_ingest` and `continuity_check` as for any other generation.

Runners (no paid service, no account, no credits):

  ltx-mlx   LTX-2.5 on Apple Silicon through the `ltx-2-mlx` command from
            ltx-2-studio (MIT). Weights: Lightricks/LTX-2.5 on Hugging Face,
            LTX-2.x Community License (free under US$10M yearly revenue).
  space     A Hugging Face Space over its Gradio API, by default Lightricks'
            official LTX-2.5 Space on free ZeroGPU (daily quota; uses your
            Hugging Face login from HF_TOKEN or ~/.cache/huggingface/token).
            Uploads only the start frame and downloads the clip: no weights
            on your machine. Keyframes mode, start frame only.
  comfyui   Any ComfyUI server you run (LTX IC-LoRA, Wan 2.2 VACE-Fun, ...),
            driven by an API-format workflow with {{placeholders}}. Loopback
            only unless --allow-remote (for a box you run, such as a Kaggle or
            Colab tunnel).

Modes:

  keyframes  first and last frame (beauty, else clay) + prompt
  control    a control video from a `sequence` pack (edges, depth or pose)
             through an IC-LoRA, with the start frame as the first image

This is a helper script, separate from the MCP server: the server and the
Blender add-on still have no network or process code. Standard library only.

  python3 scripts/localgen.py plan S01 --workspace ~/bevel -p "the keeper ties a knot"
  python3 scripts/localgen.py run  S01 --workspace ~/bevel -p "..." --model ~/models/ltx-2.5
"""

import argparse
import hashlib
import ipaddress
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid

SCHEMA = "bgmcp.handoff/1"
GEN_SCHEMA = "bgmcp.localgen/1"
CONTROL_KINDS = ("edges", "depth", "pose")
LICENSES = {
    "ltx-mlx": "LTX-2.x Community License: free for entities under US$10M annual revenue; "
               "Lightricks claims no rights in outputs (https://ltx.io/model/license)",
    "comfyui": "the license of the model your workflow loads (check its card)",
    "space": "the license of the model the Space runs (LTX-2.5: LTX-2.x Community License, "
             "free under US$10M annual revenue, outputs yours)",
}
# A Hugging Face Space call: the Space, its endpoint and the inputs in order, with
# {{placeholders}}. Inputs named *_image or *_video are uploaded first. Default:
# Lightricks' official LTX-2.5 Space (ZeroGPU, free daily quota with a Hugging Face
# login): start frame + prompt, distilled two-stage, no end frame or control video.
LTX25_SPACE = {
    "space": "https://lightricks-ltx-2-5.hf.space",
    "api": "run",
    "data": ["{{prompt}}", "{{start_image}}", "{{height}}", "{{width}}", "{{seconds}}", "{{seed}}",
             "conv", False, False, False],
    "min_side": 832, "multiple": 64, "max_seconds": 5.0,
}
PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


class GenError(Exception):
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


def load_pack(workspace, shot):
    if not re.fullmatch(r"[A-Za-z0-9 _.-]{1,64}", shot) or shot.strip(".") == "":
        raise GenError("shot names use letters, digits, space, _ . - (max 64)")
    mp = os.path.join(workspace, "handoff", shot, "handoff.json")
    if not os.path.isfile(mp):
        raise GenError(f"no pack at {mp}: run handoff_pack first")
    with open(mp) as f:
        m = json.load(f)
    if m.get("schema") != SCHEMA:
        raise GenError(f"{mp} is not a {SCHEMA} manifest")
    files = {}
    for e in m.get("files", []):
        p = os.path.join(workspace, e["path"])
        if not _inside(workspace, p):
            raise GenError(f"manifest path leaves the workspace: {e['path']}")
        files.setdefault(e["kind"], []).append({**e, "abs": p})
    m["_files"] = files
    return m


def _pick(m, kind, frame=None):
    for e in m["_files"].get(kind, []):
        if frame is None or e.get("frame") == frame:
            return e
    return None


def _verified(e):
    if not os.path.isfile(e["abs"]):
        raise GenError(f"missing pack file {e['path']}")
    if _sha256(e["abs"]) != e["sha256"]:
        raise GenError(f"{e['path']} changed since the pack was made (SHA-256 mismatch): re-run handoff_pack")
    return e["abs"]


# ------------------------------------------------------------------ sizes

def ltx_frames(n):
    """LTX wants 8k+1 frames: the smallest such count that holds the shot."""
    return max(9, ((max(n, 1) - 1 + 7) // 8) * 8 + 1)


def fit_size(w, h, long_side, multiple=64):
    """Keep the pack's aspect, longest side about long_side, both sides a multiple of 64."""
    s = long_side / max(w, h)
    rw = max(multiple, int(round(w * s / multiple)) * multiple)
    rh = max(multiple, int(round(h * s / multiple)) * multiple)
    return rw, rh


# ------------------------------------------------------------------ plan

def plan(args):
    ws = os.path.realpath(os.path.expanduser(args.workspace))
    m = load_pack(ws, args.shot)
    fps = float(m["fps"])
    n = int(m["frames"][1]) - int(m["frames"][0]) + 1
    if n > args.max_frames:
        raise GenError(f"the shot is {n} frames; --max-frames is {args.max_frames}. "
                       "Split the shot or raise --max-frames (memory grows fast with length)")
    gen_n = ltx_frames(n)
    w, h = fit_size(int(m["width"]), int(m["height"]), args.long_side)
    start_f, end_f = int(m["frames"][0]), int(m["frames"][1])
    first = _pick(m, "beauty", start_f) or _pick(m, "clay", start_f)
    last = _pick(m, "beauty", end_f) or _pick(m, "clay", end_f)
    controls = {k: _pick(m, f"{k}_video") for k in CONTROL_KINDS}
    mode = args.mode
    if mode == "auto":
        mode = "control" if args.lora and any(controls.values()) else "keyframes"
    p = {"schema": GEN_SCHEMA, "shot": args.shot, "mode": mode, "runner": args.runner,
         "fps": fps, "pack_frames": n, "frames": gen_n, "width": w, "height": h,
         "seed": args.seed, "prompt": compose_prompt(args.prompt, m), "inputs": {},
         "pack_size": [int(m["width"]), int(m["height"])]}
    if mode == "keyframes":
        if not first:
            raise GenError("keyframes mode needs beauty or clay frames in the pack")
        p["inputs"]["start_image"] = _verified(first)
        if last and end_f != start_f and not args.no_end_frame:
            p["inputs"]["end_image"] = _verified(last)
            p["end_index"] = n - 1
    elif mode == "control":
        kind = args.control or next((k for k in CONTROL_KINDS if controls[k]), None)
        if not kind or not controls.get(kind):
            raise GenError("control mode needs a control video: run handoff_pack with sequence true "
                           f"and one of {', '.join(CONTROL_KINDS)}")
        p["control"] = kind
        p["inputs"]["control_video"] = _verified(controls[kind])
        if first:
            p["inputs"]["start_image"] = _verified(first)
        if not args.lora and args.runner == "ltx-mlx":
            raise GenError("control mode needs --lora (an LTX IC-LoRA .safetensors, e.g. Union Control)")
        if args.lora:
            p["lora"] = os.path.realpath(os.path.expanduser(args.lora))
            p["lora_strength"] = args.lora_strength
    else:
        raise GenError(f"unknown mode {mode}")
    tag = args.tag or f"v{time.strftime('%Y%m%d-%H%M%S')}"
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", tag):
        raise GenError("--tag uses letters, digits, _ . - (max 40)")
    p["output"] = os.path.join(ws, "gen", f"{args.shot.replace(' ', '_')}_{tag}.mp4")
    p["workspace"] = ws
    return p


def compose_prompt(user, m):
    facts = m.get("prompt_facts") or {}
    bits = [user.strip().rstrip(".") + "."]
    if facts.get("camera_move"):
        bits.append(f"Camera: {facts['camera_move']}.")
    if facts.get("lens"):
        bits.append(f"{facts['lens']} lens.")
    return " ".join(bits)


# ------------------------------------------------------------------ runners

def ltx_command(p, args):
    exe = args.ltx or os.environ.get("LTX_CLI") or shutil.which("ltx-2-mlx")
    if not exe:
        raise GenError("ltx-2-mlx not found: install ltx-2-studio (uv sync) and pass --ltx or set LTX_CLI")
    model = args.model or os.environ.get("LTX_MODEL")
    if not model:
        raise GenError("pass --model (the Lightricks/LTX-2.5 folder) or set LTX_MODEL")
    common = ["--model", os.path.expanduser(model), "--frame-rate", f"{p['fps']:g}", "-f", str(p["frames"]),
              "-W", str(p["width"]), "-H", str(p["height"]), "-p", p["prompt"], "--seed", str(p["seed"]),
              "-o", p["output"]]
    if args.quantize:
        common += ["--quantize-on-load", args.quantize]
    ins = p["inputs"]
    if p["mode"] == "keyframes":
        cmd = [exe, "generate", "--distilled" if args.quality == "fast" else "--two-stage", *common,
               "--image", ins["start_image"], "0", f"{args.image_strength:g}"]
        if "end_image" in ins:
            cmd += ["--image", ins["end_image"], str(p["end_index"]), f"{args.image_strength:g}"]
    else:
        cmd = [exe, "ic-lora", *common, "--lora", p["lora"], f"{p['lora_strength']:g}",
               "--video-conditioning", ins["control_video"], f"{args.control_strength:g}"]
        if "start_image" in ins:
            cmd += ["--image", ins["start_image"], "0", f"{args.image_strength:g}"]
    return cmd + list(args.extra or [])


def run_ltx(p, args):
    cmd = ltx_command(p, args)
    p["command"] = cmd
    if args.dry_run:
        return
    os.makedirs(os.path.dirname(p["output"]), exist_ok=True)
    r = subprocess.run(cmd, cwd=args.ltx_cwd or None)
    if r.returncode != 0:
        raise GenError(f"ltx-2-mlx exited with {r.returncode}")


def _check_url(url, allow_remote):
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise GenError("--comfy-url must be http(s)://host:port")
    if allow_remote:
        return url.rstrip("/")
    host = u.hostname
    try:
        ok = ipaddress.ip_address(host).is_loopback
    except ValueError:
        ok = host == "localhost"
    if not ok:
        raise GenError("--comfy-url is not on this machine: pass --allow-remote for a server you run yourself")
    return url.rstrip("/")


def fill_workflow(wf, values):
    """Replace {{name}} in every string. A string that is exactly one placeholder takes the value's type."""
    missing = set()

    def sub(v):
        if isinstance(v, dict):
            return {k: sub(x) for k, x in v.items()}
        if isinstance(v, list):
            return [sub(x) for x in v]
        if isinstance(v, str):
            whole = PLACEHOLDER.fullmatch(v)
            if whole:
                if whole.group(1) not in values:
                    missing.add(whole.group(1))
                    return v
                return values[whole.group(1)]

            def one(mt):
                if mt.group(1) not in values:
                    missing.add(mt.group(1))
                    return mt.group(0)
                return str(values[mt.group(1)])
            return PLACEHOLDER.sub(one, v)
        return v

    out = sub(wf)
    if missing:
        raise GenError(f"the workflow uses placeholders this shot does not provide: {', '.join(sorted(missing))}")
    return out


def _http(method, url, data=None, headers=None, timeout=60):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (checked URL)
        return r.read()


def _upload(base, path):
    boundary = uuid.uuid4().hex
    name = os.path.basename(path)
    with open(path, "rb") as f:
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{name}\"\r\n"
                f"Content-Type: application/octet-stream\r\n\r\n").encode() + f.read() + \
               (f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue"
                f"\r\n--{boundary}--\r\n").encode()
    r = json.loads(_http("POST", base + "/upload/image", body,
                         {"Content-Type": f"multipart/form-data; boundary={boundary}"}))
    return f"{r['subfolder']}/{r['name']}" if r.get("subfolder") else r["name"]


def run_comfy(p, args):
    base = _check_url(args.comfy_url, args.allow_remote)
    if not args.workflow:
        raise GenError("comfyui needs --workflow (an API-format workflow JSON with {{placeholders}})")
    with open(os.path.expanduser(args.workflow)) as f:
        wf = json.load(f)
    values = {k: p[k] for k in ("prompt", "width", "height", "frames", "fps", "seed")}
    values["end_index"] = p.get("end_index", p["frames"] - 1)
    if args.lora:
        values["lora"] = os.path.basename(args.lora)
        values["lora_strength"] = args.lora_strength
    p["command"] = ["comfyui", base, os.path.realpath(os.path.expanduser(args.workflow))]
    if args.dry_run:
        for k, path in p["inputs"].items():
            values[k] = os.path.basename(path)
        fill_workflow(wf, values)
        return
    for k, path in p["inputs"].items():
        values[k] = _upload(base, path)
    body = json.dumps({"prompt": fill_workflow(wf, values), "client_id": uuid.uuid4().hex}).encode()
    pid = json.loads(_http("POST", base + "/prompt", body, {"Content-Type": "application/json"}))["prompt_id"]
    deadline = time.monotonic() + args.timeout
    while True:
        hist = json.loads(_http("GET", base + "/history/" + urllib.parse.quote(pid)))
        if pid in hist:
            entry = hist[pid]
            status = entry.get("status", {})
            if status.get("status_str") == "error":
                raise GenError(f"ComfyUI reported an error: {json.dumps(status.get('messages', []))[:400]}")
            outs = [o for node in entry.get("outputs", {}).values()
                    for key in ("gifs", "videos", "images") for o in node.get(key, [])
                    if str(o.get("filename", "")).lower().endswith((".mp4", ".webm", ".mov", ".mkv"))]
            if outs:
                break
            if status.get("completed"):
                raise GenError("ComfyUI finished without a video output: save the result with a video node")
        if time.monotonic() > deadline:
            raise GenError(f"no result after {args.timeout} s (prompt {pid} may still be running)")
        time.sleep(args.poll)
    o = outs[0]
    q = urllib.parse.urlencode({"filename": o["filename"], "subfolder": o.get("subfolder", ""),
                                "type": o.get("type", "output")})
    data = _http("GET", base + "/view?" + q, timeout=600)
    os.makedirs(os.path.dirname(p["output"]), exist_ok=True)
    ext = os.path.splitext(o["filename"])[1].lower()
    if ext != ".mp4":
        p["output"] = os.path.splitext(p["output"])[0] + ext
    with open(p["output"], "wb") as f:
        f.write(data)


def _hf_token():
    tok = os.environ.get("HF_TOKEN")
    path = os.path.expanduser(os.environ.get("HF_TOKEN_PATH", "~/.cache/huggingface/token"))
    if not tok and os.path.isfile(path):
        with open(path) as f:
            tok = f.read().strip()
    return tok or None


def _space_base(url, allow_remote):
    u = urllib.parse.urlparse(url)
    if u.scheme == "https" and u.hostname and u.hostname.endswith(".hf.space"):
        return url.rstrip("/")
    return _check_url(url, allow_remote)


def space_size(p, spec):
    """Spaces snap to their own grid: keep the pack's aspect with the short side at min_side."""
    m, short = spec.get("multiple", 64), spec.get("min_side", 832)
    w, h = p["pack_size"]
    s = short / min(w, h)
    return (max(m, int(round(w * s / m)) * m), max(m, int(round(h * s / m)) * m))


def _sse_result(raw):
    """The last 'complete' (or 'error') event of a Gradio call stream."""
    event, out = None, None
    for line in raw.decode("utf-8", "replace").splitlines():
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:") and event in ("complete", "error"):
            data = line[5:].strip()
            if event == "error":
                raise GenError(f"the Space reported an error: {data[:300]} (ZeroGPU quota used up, or busy)")
            out = json.loads(data)
    if out is None:
        raise GenError("the Space returned no result")
    return out


def _find_video(obj):
    if isinstance(obj, dict):
        for k in ("video", "value"):
            if k in obj:
                v = _find_video(obj[k])
                if v:
                    return v
        u = obj.get("url") or obj.get("path")
        if isinstance(u, str) and u.lower().split("?")[0].endswith((".mp4", ".webm", ".mov")):
            return obj
    if isinstance(obj, list):
        for x in obj:
            v = _find_video(x)
            if v:
                return v
    return None


def run_space(p, args):
    spec = dict(LTX25_SPACE)
    if args.space_call:
        with open(os.path.expanduser(args.space_call)) as f:
            spec.update(json.load(f))
    base = _space_base(args.space or spec["space"], args.allow_remote)
    if p["mode"] != "keyframes":
        raise GenError("the space runner does keyframes only (control video needs ltx-mlx or comfyui)")
    w, h = space_size(p, spec)
    secs = min(round(p["pack_frames"] / p["fps"] * 2) / 2, float(spec.get("max_seconds", 5.0)))
    values = {"prompt": p["prompt"], "width": w, "height": h, "seconds": max(1.0, secs), "seed": p["seed"],
              "frames": p["frames"], "fps": p["fps"]}
    p.update(width=w, height=h, space=base, api=spec["api"])
    p["command"] = ["space", base, spec["api"]]
    headers = {}
    tok = _hf_token()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    used = set(PLACEHOLDER.findall(json.dumps(spec["data"])))
    uploads = {k: v for k, v in p["inputs"].items() if k in used}
    if args.dry_run:
        for k, v in uploads.items():
            values[k] = os.path.basename(v)
        fill_workflow(spec["data"], values)
        return
    for k, path in uploads.items():
        boundary = uuid.uuid4().hex
        with open(path, "rb") as f:
            body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; "
                    f"filename=\"{os.path.basename(path)}\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode() \
                + f.read() + f"\r\n--{boundary}--\r\n".encode()
        got = json.loads(_http("POST", base + "/gradio_api/upload", body,
                               {**headers, "Content-Type": f"multipart/form-data; boundary={boundary}"}))
        values[k] = {"path": got[0], "meta": {"_type": "gradio.FileData"}, "orig_name": os.path.basename(path)}
    data = fill_workflow(spec["data"], values)
    ev = json.loads(_http("POST", f"{base}/gradio_api/call/{spec['api']}", json.dumps({"data": data}).encode(),
                          {**headers, "Content-Type": "application/json"}))["event_id"]
    raw = _http("GET", f"{base}/gradio_api/call/{spec['api']}/{ev}", headers=headers, timeout=args.timeout)
    out = _sse_result(raw)
    vid = _find_video(out)
    if not vid:
        raise GenError(f"no video in the Space's answer: {json.dumps(out)[:300]}")
    url = vid.get("url") or f"{base}/gradio_api/file={vid['path']}"
    if not url.startswith(base + "/"):
        raise GenError("the Space pointed the download at another host; refusing")
    blob = _http("GET", url, headers=headers, timeout=600)
    os.makedirs(os.path.dirname(p["output"]), exist_ok=True)
    with open(p["output"], "wb") as f:
        f.write(blob)
    p["space_answer"] = [x for x in out if isinstance(x, (str, int, float))]


# ------------------------------------------------------------------ after

def trim(p):
    """Cut the 8k+1 padding back to the pack's frame count, so plate_ingest sees the same duration."""
    extra = p["frames"] - p["pack_frames"]
    if extra <= 0 or not shutil.which("ffmpeg"):
        return False
    tmp = p["output"] + ".trim.mp4"
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", p["output"], "-frames:v", str(p["pack_frames"]),
                        "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", "-c:a", "copy", tmp])
    if r.returncode != 0:
        if os.path.exists(tmp):
            os.remove(tmp)
        return False
    os.replace(tmp, p["output"])
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("action", choices=("plan", "run"))
    ap.add_argument("shot")
    ap.add_argument("--workspace", default=os.environ.get("BEVEL_WORKSPACE") or os.environ.get("BGMCP_WORKSPACE", "."))
    ap.add_argument("-p", "--prompt", required=True, help="subject + action + light + mood; camera facts are added")
    ap.add_argument("--runner", choices=("ltx-mlx", "comfyui", "space"), default="ltx-mlx",
                    help="space = a free Hugging Face Space (default Lightricks/LTX-2.5) over its Gradio API")
    ap.add_argument("--space", help="Space URL (default https://lightricks-ltx-2-5.hf.space)")
    ap.add_argument("--space-call", help="JSON {space, api, data:[...{{placeholders}}]} for another Space")
    ap.add_argument("--mode", choices=("auto", "keyframes", "control"), default="auto")
    ap.add_argument("--control", choices=CONTROL_KINDS)
    ap.add_argument("--no-end-frame", action="store_true", help="first frame only")
    ap.add_argument("--long-side", type=int, default=768, help="longest side in pixels (default 768)")
    ap.add_argument("--max-frames", type=int, default=121)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--tag", help="version tag in the output name (default a timestamp)")
    ap.add_argument("--quality", choices=("fast", "high"), default="fast", help="fast = distilled, high = two-stage dev")
    ap.add_argument("--image-strength", type=float, default=1.0)
    ap.add_argument("--lora", help="IC-LoRA .safetensors for control mode")
    ap.add_argument("--lora-strength", type=float, default=1.0)
    ap.add_argument("--control-strength", type=float, default=1.0)
    ap.add_argument("--ltx", help="path to ltx-2-mlx (default LTX_CLI or PATH)")
    ap.add_argument("--ltx-cwd", help="working directory for ltx-2-mlx")
    ap.add_argument("--model", help="LTX-2.5 weights folder (default LTX_MODEL)")
    ap.add_argument("--quantize", choices=("4", "8", "none"))
    ap.add_argument("--comfy-url", default="http://127.0.0.1:8188")
    ap.add_argument("--allow-remote", action="store_true")
    ap.add_argument("--workflow")
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--poll", type=float, default=3.0)
    ap.add_argument("--dry-run", action="store_true", help="print the command or check the workflow, run nothing")
    ap.add_argument("extra", nargs="*", help="after --: passed to ltx-2-mlx as is")
    args = ap.parse_args(argv)
    if not 128 <= args.long_side <= 2048:
        ap.error("--long-side must be 128..2048")
    if not 9 <= args.max_frames <= 481:
        ap.error("--max-frames must be 9..481")
    try:
        p = plan(args)
        if args.action == "plan":
            p["command"] = ltx_command(p, args) if args.runner == "ltx-mlx" and (args.model or os.environ.get("LTX_MODEL")) \
                and (args.ltx or os.environ.get("LTX_CLI") or shutil.which("ltx-2-mlx")) else None
            print(json.dumps(p, indent=1))
            return 0
        t0 = time.monotonic()
        {"ltx-mlx": run_ltx, "comfyui": run_comfy, "space": run_space}[args.runner](p, args)
        if args.dry_run:
            print(shlex.join(p["command"]) if args.runner == "ltx-mlx" else "request OK: every placeholder filled")
            return 0
        if not os.path.isfile(p["output"]):
            raise GenError(f"the runner finished but wrote no {p['output']}")
        p["trimmed_to_pack"] = trim(p)
        p["seconds"] = round(time.monotonic() - t0, 1)
        p["sha256"] = _sha256(p["output"])
        p["license"] = LICENSES[args.runner]
        p["cost"] = "local compute only, no credits"
        rel = os.path.relpath(p["output"], p["workspace"])
        p["next"] = [{"tool": "plate_ingest", "args": {"path": rel, "name": os.path.splitext(os.path.basename(rel))[0],
                                                       "shot": args.shot}},
                     {"tool": "continuity_check", "args": {"shot": args.shot,
                                                           "clip": os.path.splitext(os.path.basename(rel))[0]}}]
        side = os.path.splitext(p["output"])[0] + ".json"
        with open(side, "w") as f:
            json.dump({k: v for k, v in p.items() if k != "workspace"}, f, indent=1)
        print(json.dumps({"output": rel, "seconds": p["seconds"], "sidecar": os.path.relpath(side, p["workspace"]),
                          "next": p["next"]}, indent=1))
        return 0
    except GenError as e:
        print(f"localgen: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
