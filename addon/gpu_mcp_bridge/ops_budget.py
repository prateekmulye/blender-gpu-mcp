"""How much worse is a draft than the finished picture, and what does it cost?

Every draft is compared with a reference of the same scene in linear light, on
32-bit float pictures, before any view transform, compositing or 8-bit rounding.
The reference is made of two halves with their own random numbers: how far the
halves differ tells how noisy the reference itself is, and that part is taken
off, so a draft is not blamed for it. A reference with the draft's own numbers
would share its noise and make every draft look better than it is.
Same rules as ops.py: checked before anything renders, no eval or exec.
"""

import json
import math
import os
import shutil
import tempfile
import time

import bpy
import numpy as np

from . import ops, outputs
from .ops import OpError, _configure_render, _int, _num, _path, _render_format, _scene, progress
from .ops_color import _exr_parts, _rel
from .playback import Playback
from .render_scope import Scope

AREA = 16  # pixels: a fault smaller than this is seen as one place


def _bigger(px, h, w):
    """A small picture stretched to h by w, straight lines between pixel middles, as a viewer would show it."""
    for axis, n in ((0, h), (1, w)):
        have = px.shape[axis]
        if have == n:
            continue
        at = np.clip((np.arange(n) + 0.5) * have / n - 0.5, 0, have - 1)
        lo = np.floor(at).astype(int)
        hi = np.minimum(lo + 1, have - 1)
        t = (at - lo).astype(np.float32).reshape([-1 if i == axis else 1 for i in range(3)])
        px = np.take(px, lo, axis) * (1 - t) + np.take(px, hi, axis) * t
    return px


def _rms(a):
    return float(np.sqrt(np.mean(np.square(a, dtype=np.float64))))


def _worst(diff, ref):
    """The place that is most wrong: its error and where it is, from the top left, in percent of the picture."""
    h, w = diff.shape[:2]
    square = np.mean(np.square(diff, dtype=np.float64), axis=2)
    ys, xs = np.arange(0, h, AREA), np.arange(0, w, AREA)
    total = np.add.reduceat(np.add.reduceat(square, ys, 0), xs, 1)
    size = np.outer(np.diff(np.append(ys, h)), np.diff(np.append(xs, w)))
    y, x = np.unravel_index(np.argmax(total / size), total.shape)
    return math.sqrt(total[y, x] / size[y, x]), [round(100 * (xs[x] + AREA / 2) / w), round(100 * (ys[y] + AREA / 2) / h)]


def _plans(args):
    drafts = args.get("drafts")
    if not isinstance(drafts, list) or not 1 <= len(drafts) <= 6:
        raise OpError("drafts must list 1 to 6 settings to try")
    out = []
    for i, d in enumerate(drafts):
        out.append({"engine": d.get("engine", "cycles"), "samples": _int(d, "samples", 64, 1, 4096), "denoise": bool(d.get("denoise", False)),
                    "scale": _num(d, "scale", 1.0, 0.1, 1.0)})
        if out[-1]["engine"] != "cycles" and out[-1]["denoise"]:
            raise OpError(f"drafts[{i}]: denoise is for cycles")
    return out


def op_draft_check(args):
    sc = _scene()
    if sc.camera is None:
        raise OpError("the scene has no camera")
    plans = _plans(args)
    frames = args.get("frames") or [sc.frame_current]
    if len(set(frames)) != len(frames):
        raise OpError("frames names one twice")
    deep = _int(args, "reference_samples", 512, 2, 8192)
    most = max(p["samples"] for p in plans if p["engine"] == "cycles") if any(p["engine"] == "cycles" for p in plans) else 0
    if deep < 4 * most:
        raise OpError(f"a reference of {deep} samples says little about a draft of {most}. Give reference_samples of at least {4 * most}")
    r = sc.render
    width = _int(args, "width", max(16, round(r.resolution_x * r.resolution_percentage / 100)), 16, 4096)
    height = _int(args, "height", max(16, round(r.resolution_y * r.resolution_percentage / 100)), 16, 4096)
    folder = _path(args, "output", ()) if args.get("output") else None
    limits = {k: _num(args, k, None, 0.0001, 1e6) for k in ("max_error_percent", "max_seconds") if k in args}
    work = tempfile.mkdtemp(prefix="bgmcp-draft-")
    seed = sc.cycles.seed
    refs, tries, seconds, device = [], [[] for _ in plans], [[] for _ in plans], None
    steps, done = len(frames) * (2 + len(plans)) + 1, 0

    def shot(name, engine, samples, denoise, scale, number):
        nonlocal device, done
        why = ops.ASKER_GONE and ops.ASKER_GONE()
        if why:
            raise OpError(f"{why}, after {done} of {steps} pictures. Nothing was kept: a comparison needs all of them")
        w, h = max(16, round(width * scale)), max(16, round(height * scale))
        ask = {"engine": engine, "samples": samples, "denoise": denoise, "width": w, "height": h, "transparent": r.film_transparent,
               **({"device": args["device"]} if "device" in args else {})}
        _, used = _configure_render(ask)
        if engine == "cycles":
            device = used["device"]
            sc.cycles.seed = number
            sc.cycles.use_adaptive_sampling = not name.startswith("reference")
        r.use_compositing = r.use_sequencer = False
        _render_format(r.image_settings, "OPEN_EXR")
        r.image_settings.color_depth, r.image_settings.color_mode, r.image_settings.exr_codec = "32", "RGB", "ZIP"
        r.use_file_extension = True
        r.filepath = os.path.join(work, name + ".exr")
        t0 = time.monotonic()
        try:
            bpy.ops.render.render(write_still=True)
        except RuntimeError as e:
            raise OpError(f"render failed: {str(e)[:300]}")
        took = time.monotonic() - t0
        parts, _ = _exr_parts(r.filepath)
        done += 1
        progress(f"{name}: {done} of {steps} pictures")
        px = np.stack([parts[c] for c in "RGB"], axis=2)
        if not np.isfinite(px).all():
            raise OpError(f"{name} has pixels that are not numbers, so it cannot be compared")
        return px, took

    try:
        with Scope(sc, True):
            film = r.film_transparent
            played = Playback(sc)
            played.to(frames[0])
            shot("warmup", "cycles", 1, False, 1.0, seed)  # loading the scene is not a draft's cost
            for f in frames:
                played.to(f)
                r.film_transparent = film
                halves = [shot(f"reference_{f}_{n}", "cycles", deep // 2, False, 1.0, (seed + 7919 * (n + 1)) % 2**31)[0] for n in (0, 1)]
                refs.append((sum(halves) / 2, _rms(halves[0] - halves[1]) / 2))
                for i, p in enumerate(plans):
                    px, took = shot(f"draft{i + 1}_{f}", p["engine"], p["samples"], p["denoise"], p["scale"], seed)
                    tries[i].append(_bigger(px, height, width))
                    seconds[i].append(took)
        level = _rms(np.stack([ref for ref, _ in refs]))
        if level <= 0:
            raise OpError("the reference is completely black, so there is nothing to compare. Check the lights and the camera")
        percent = lambda v: round(100 * v / level, 3)  # noqa: E731
        noise = math.sqrt(sum(n * n for _, n in refs) / len(refs))
        rows = []
        for i, p in enumerate(plans):
            diffs = [px - ref for px, (ref, _) in zip(tries[i], refs)]
            raw = math.sqrt(sum(_rms(d) ** 2 for d in diffs) / len(diffs))
            error = math.sqrt(max(raw * raw - noise * noise, 0))
            worst, place, at = max((*_worst(d, ref), f) for d, (ref, _), f in zip(diffs, refs, frames))
            row = {**p, "error_percent": percent(error), "worst_area_percent": percent(worst), "worst_area_at": place, "worst_area_frame": at,
                   "brightness_percent": round(100 * (sum(float(px.mean(dtype=np.float64)) for px in tries[i]) / sum(float(ref.mean(dtype=np.float64)) for ref, _ in refs) - 1), 3),
                   "seconds_per_frame": round(sum(seconds[i]) / len(frames), 3)}
            pairs = [n for n in range(len(frames) - 1) if frames[n + 1] == frames[n] + 1]
            if pairs:
                steps_wrong = [_rms(diffs[n + 1] - diffs[n]) for n in pairs]
                row["flicker_percent"] = percent(math.sqrt(sum(s * s for s in steps_wrong) / len(pairs)))
            if raw < 2 * noise:
                row["note"] = "this is close to the reference's own noise: give more reference_samples to measure it"
            if "max_error_percent" in limits:
                row["error_ok"] = row["error_percent"] <= limits["max_error_percent"]
                if p["engine"] == "cycles" and not p["denoise"] and p["scale"] == 1 and not row["error_ok"]:
                    row["samples_estimate"] = math.ceil(p["samples"] * (row["error_percent"] / limits["max_error_percent"]) ** 2)
            if "max_seconds" in limits:
                row["seconds_ok"] = row["seconds_per_frame"] <= limits["max_seconds"]
            if "shot_frames" in args:
                row["shot_minutes"] = round(row["seconds_per_frame"] * _int(args, "shot_frames", 1, 1, 1_000_000) / 60, 2)
            rows.append(row)
        out = {"drafts": rows, "reference": {"samples": deep // 2 * 2, "own_noise_percent": percent(noise)}, "frames": frames,
               "size": [width, height], "device": device, "measured_on": "linear light, 32-bit float, before view transform and compositing"}
        if limits:
            fit = [n for n, row in enumerate(rows) if row.get("error_ok", True) and row.get("seconds_ok", True)]
            out["cheapest_that_fits"] = min(fit, key=lambda n: rows[n]["seconds_per_frame"]) + 1 if fit else None
        if folder:
            os.makedirs(folder, exist_ok=True)
            with outputs.bundle(folder, "report.json") as stage:
                for name in sorted(os.listdir(work)):
                    if not name.startswith("warmup"):
                        shutil.copyfile(os.path.join(work, name), os.path.join(stage, name))
                with open(os.path.join(stage, "report.json"), "w", encoding="utf-8") as fh:
                    json.dump(out, fh, indent=1)
            out["folder"] = _rel(folder)
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


OPS = {"draft_check": op_draft_check}
