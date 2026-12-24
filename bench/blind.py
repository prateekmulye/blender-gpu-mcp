"""Trials another person can check: freeze the task, seal what was made, open it again from scratch.

    python3 bench/blind.py run SPEC.json TRIAL_DIR --exe SERVER       # scripted: run the listed calls, then seal
    python3 bench/blind.py seal SPEC.json TRIAL_DIR --scene FILE --arm agent --by "who or what made it" [--log FILE] [--failed "why"]
    python3 bench/blind.py review TRIAL_DIR REVIEW_DIR                 # fresh Blender, no server, no add-on
    python3 bench/blind.py pair REVIEW_A REVIEW_B SHEET_DIR            # unlabelled pictures; the key is kept apart
    python3 bench/blind.py vote SHEET_DIR --reviewer NAME --answer SHOT=left|right|tie ...
    python3 bench/blind.py ledger LEDGER.jsonl                         # every trial, failures included, and proof none was removed

A spec freezes prompt, inputs, seed, cameras, crop, light, render settings, budget, delivery format and tolerance.
Its digest goes into the sealed trial, so a spec changed afterwards no longer matches.

The review never trusts the maker. It checks every digest, opens the saved file with scripts off, brings its own
cameras and render settings, and writes two separate results: `structure` (what is in the file and still editable)
and `images` (what the fixed cameras see). Neither is ever folded into the other, and neither says which looks
better: that is what `pair` and `vote` are for, with people.

Trials of different arms (scripted, agent, human) are never counted together. Needs BLENDER_PATH. Standard library only.
"""
import argparse
import array
import hashlib
import json
import os
import platform
import random
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

ARMS = ("scripted", "agent", "human")
NEEDED = {"id", "prompt", "inputs", "seed", "cameras", "light", "render", "budget", "delivery", "tolerance", "expect"}


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def canon(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def load_spec(path):
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    missing = NEEDED - set(spec)
    if missing:
        sys.exit(f"{path} does not freeze {', '.join(sorted(missing))}")
    for name, want in spec["inputs"].items():
        got = digest(Path(path).parent / name)
        if got != want:
            sys.exit(f"input {name} is not the frozen one: {got}")
    return spec


def machine():
    blender = subprocess.run([os.environ["BLENDER_PATH"], "--version"], capture_output=True, text=True).stdout.splitlines()
    return {"system": platform.platform(), "machine": platform.machine(), "cores": os.cpu_count(), "blender": blender[0] if blender else "unknown"}


# ------------------------------------------------------------------ the ledger

def ledger_rows(path):
    rows, last = [], "start"
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        row = json.loads(line)
        claimed = row.pop("line_sha256")
        if row["after"] != last or hashlib.sha256(canon(row)).hexdigest() != claimed:
            sys.exit(f"{path} line {n} was changed, or a line before it was removed")
        last = claimed
        rows.append(row)
    return rows, last


def record(folder, entry):
    """Each line carries the digest of the one before, so a failure cannot be dropped quietly."""
    path = Path(folder).resolve().parent / "ledger.jsonl"
    _rows, last = ledger_rows(path) if path.exists() else ([], "start")
    row = {"t": int(time.time()), "after": last, **entry}
    row["line_sha256"] = hashlib.sha256(canon(row)).hexdigest()
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")


# ------------------------------------------------------------------ making and sealing

def new_folder(path):
    path = Path(path)
    if path.exists():
        sys.exit(f"{path} exists: every attempt gets its own folder, and earlier ones are kept")
    path.mkdir(parents=True)
    return path


def seal(spec_path, spec, folder, arm, by, scene, log, status, note, spent):
    files = {}
    shutil.copy(spec_path, folder / "spec.json")
    if scene and Path(scene).is_file():
        shutil.copy(scene, folder / "scene.blend")
    if log and Path(log).is_file() and Path(log).resolve() != (folder / "log.jsonl").resolve():
        shutil.copy(log, folder / "log.jsonl")
    for f in sorted(folder.iterdir()):
        if f.is_file():
            files[f.name] = digest(f)
    if status == "made" and "scene.blend" not in files:
        status, note = "failed", note or "no scene was delivered"
    trial = {"trial": secrets.token_hex(6), "spec": spec["id"], "arm": arm, "made_by": by, "status": status, "note": note,
             "files": files, "machine": machine(), "spent": spent}
    write(folder / "trial.json", trial)
    record(folder, {"what": "trial", "trial": trial["trial"], "spec": spec["id"], "arm": arm, "status": status, "note": note,
                    "trial_sha256": digest(folder / "trial.json")})
    print(f"{status}{note and f' ({note})'}: trial {trial['trial']} ({arm}) in {folder}")
    return status


def run(args):
    """Play the spec's list of calls through the real server, within the budget."""
    spec = load_spec(args.spec)
    folder = new_folder(args.folder)
    ws = folder / "workspace"
    ws.mkdir()
    exe = str(Path(args.exe).resolve())
    p = subprocess.Popen([exe, "serve", "--workspace", str(ws), "--no-resume", "--toolsets", "all"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    began, status, note, calls = time.monotonic(), "made", "", 0
    with open(folder / "log.jsonl", "w", encoding="utf-8") as log:
        def ask(method, params, ident):
            p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": ident, "method": method, "params": params}) + "\n")
            p.stdin.flush()
            for line in p.stdout:
                m = json.loads(line)
                if m.get("id") == ident:
                    return m
            raise RuntimeError("the server stopped")
        try:
            ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "blind", "version": "1"}}, 0)
            p.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
            for i, (tool, call) in enumerate([*spec["calls"], ["save_blend", {"output": "scene.blend"}]], 1):
                if time.monotonic() - began > spec["budget"]["seconds"] or i > spec["budget"]["calls"] + 1:
                    raise RuntimeError("the budget ran out")
                at = time.monotonic()
                m = ask("tools/call", {"name": tool, "arguments": call}, i)
                calls += 1
                bad = "error" in m or m["result"].get("isError", False)
                log.write(json.dumps({"tool": tool, "arguments": call, "seconds": round(time.monotonic() - at, 3), "error": bad, "answer": m.get("result", m.get("error"))}) + "\n")
                if bad:
                    raise RuntimeError(f"call {i}, {tool}, was refused")
        except (RuntimeError, OSError, ValueError) as e:
            status, note = "failed", str(e)
        finally:
            p.stdin.close()
            try:
                p.wait(60)
            except subprocess.TimeoutExpired:
                p.kill()
    spent = {"seconds": round(time.monotonic() - began, 1), "calls": calls}
    made_by = f"scripted calls through server {digest(exe)[:12]}"
    return 0 if seal(args.spec, spec, folder, "scripted", made_by, ws / "scene.blend", None, status, note, spent) == "made" else 1


def seal_other(args):
    spec = load_spec(args.spec)
    folder = new_folder(args.folder)
    status = "failed" if args.failed else "made"
    return 0 if seal(args.spec, spec, folder, args.arm, args.by, args.scene, args.log, status, args.failed or "", json.loads(args.spent)) == "made" else 1


# ------------------------------------------------------------------ the independent review

def check_sealed(folder):
    trial = json.loads((folder / "trial.json").read_text(encoding="utf-8"))
    rows, _ = ledger_rows(folder.resolve().parent / "ledger.jsonl")
    if not any(r.get("trial_sha256") == digest(folder / "trial.json") for r in rows):
        sys.exit(f"{folder}/trial.json is not the one in the ledger")
    for name, want in trial["files"].items():
        if not (folder / name).is_file() or digest(folder / name) != want:
            sys.exit(f"{name} is not the file that was sealed")
    return trial


def judge_structure(found, expect, near):
    """Every expectation the frozen spec lists, met or not. Nothing else is claimed."""
    out = []
    objects = {o["name"]: o for o in found["objects"]}

    def say(what, ok, saw):
        out.append({"check": what, "met": bool(ok), "saw": saw})
    for name, want in expect.get("objects", {}).items():
        o = objects.get(name)
        say(f"{name} exists", o is not None, o and o["type"])
        for k, v in want.items():
            saw = o and o.get(k)
            if k.startswith("least_"):
                saw = o and o.get(k[6:])
                ok = saw is not None and (len(saw) if isinstance(saw, list) else saw) >= v
            elif isinstance(v, list) and v and isinstance(v[0], (int, float)):
                ok = saw is not None and len(saw) == len(v) and all(abs(a - b) <= near for a, b in zip(saw, v))
            elif isinstance(v, list):
                ok = saw is not None and set(v) <= set(saw)
            else:
                ok = saw == v
            say(f"{name}.{k} is {v}", ok, saw)
    for k, v in expect.get("least", {}).items():
        say(f"at least {v} {k}", found["counts"].get(k, 0) >= v, found["counts"].get(k, 0))
    say("no missing files", not found["missing_files"], found["missing_files"])
    return out


def review(args):
    folder, out = Path(args.trial), new_folder(args.out)
    trial = check_sealed(folder)
    spec = json.loads((folder / "spec.json").read_text(encoding="utf-8"))
    result = {"trial": trial["trial"], "arm": trial["arm"], "spec": spec["id"], "prompt": spec["prompt"], "digests": "all match", "machine": machine(), "reviewer_script": digest(__file__)}
    if "scene.blend" not in trial["files"]:
        result.update(structure=None, images=None, note="nothing was delivered: " + trial["note"])
    else:
        # A copy of the sealed file, so that the review cannot change it.
        shutil.copy(folder / "scene.blend", out / "scene.blend")
        p = subprocess.run([os.environ["BLENDER_PATH"], "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
                            "-P", str(Path(__file__).resolve()), "--", str(out.resolve()), str((folder / "spec.json").resolve())],
                           capture_output=True, text=True, timeout=spec["budget"].get("review_seconds", 1800))
        if p.returncode or not (out / "found.json").is_file():
            result.update(structure=None, images=None, note="the file could not be opened and rendered: " + (p.stdout + p.stderr)[-600:])
        else:
            found = json.loads((out / "found.json").read_text(encoding="utf-8"))
            checks = judge_structure(found, spec["expect"], spec["tolerance"]["units"])
            result["structure"] = {"met": sum(c["met"] for c in checks), "of": len(checks), "checks": checks}
            result["images"] = {n: {**m, "sha256": digest(out / f"{n}.png")} for n, m in found["images"].items()}
            blank = [n for n, m in found["images"].items() if m["spread"] < 0.01]
            result["images_blank"] = blank
        (out / "scene.blend").unlink()
    write(out / "review.json", result)
    record(folder, {"what": "review", "trial": trial["trial"], "arm": trial["arm"], "review_sha256": digest(out / "review.json"),
                    "structure": result["structure"] and [result["structure"]["met"], result["structure"]["of"]], "opened": result["structure"] is not None})
    if result["structure"] is None:
        print(result["note"])
        return 1
    print(f"structure: {result['structure']['met']} of {result['structure']['of']} met")
    for c in result["structure"]["checks"]:
        if not c["met"]:
            print(f"  not met: {c['check']} (saw {c['saw']})")
    print(f"images: {', '.join(result['images'])}" + (f"; blank: {', '.join(result['images_blank'])}" if result["images_blank"] else ""))
    return 0 if result["structure"]["met"] == result["structure"]["of"] and not result["images_blank"] else 1


# ------------------------------------------------------------------ people compare without knowing

def pair(args):
    a, b = Path(args.a), Path(args.b)
    ra, rb = (json.loads((x / "review.json").read_text(encoding="utf-8")) for x in (a, b))
    if ra["spec"] != rb["spec"]:
        sys.exit("the two trials answer different specs")
    if not ra["images"] or not rb["images"]:
        sys.exit("one of them delivered nothing to look at: that is a failed trial, not a comparison")
    out = new_folder(args.sheet)
    rnd, key = random.SystemRandom(), {}
    for shot in ra["images"]:
        flip = rnd.random() < 0.5
        left, right = ((b, rb), (a, ra)) if flip else ((a, ra), (b, rb))
        for side, (x, r) in (("left", left), ("right", right)):
            shutil.copy(x / f"{shot}.png", out / f"{shot}-{side}.png")
            key.setdefault(shot, {})[side] = r["trial"]
    keyfile = out.parent / f"{out.name}.key.json"
    write(keyfile, key)
    write(out / "sheet.json", {"question": "Which picture better answers the prompt?", "answers": "left, right or tie", "shots": sorted(key),
                               "prompt": ra["prompt"],
                               "key_sha256": digest(keyfile)})
    print(f"show {out} to reviewers; keep {keyfile} from them")
    return 0


def vote(args):
    sheet = Path(args.sheet)
    info = json.loads((sheet / "sheet.json").read_text(encoding="utf-8"))
    keyfile = sheet.parent / f"{sheet.name}.key.json"
    if digest(keyfile) != info["key_sha256"]:
        sys.exit("the key was changed after the sheet was made")
    said = dict(x.split("=", 1) for x in args.answer)
    if sorted(said) != info["shots"] or not set(said.values()) <= {"left", "right", "tie"}:
        sys.exit(f"answer every shot ({', '.join(info['shots'])}) with left, right or tie")
    key = json.loads(keyfile.read_text(encoding="utf-8"))
    with open(sheet.parent / f"{sheet.name}.votes.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"reviewer": args.reviewer, "said": said, "preferred": {s: key[s].get(v, "tie") for s, v in said.items()}}, sort_keys=True) + "\n")
    print("recorded")
    return 0


def show_ledger(args):
    rows, _ = ledger_rows(args.ledger)
    for arm in ARMS:
        tried = [r for r in rows if r["what"] == "trial" and r["arm"] == arm]
        if tried:
            failed = [r for r in tried if r["status"] != "made"]
            print(f"{arm}: {len(tried)} tried, {len(failed)} delivered nothing" + "".join(f"\n  {r['trial']}: {r['note']}" for r in failed))
    print(f"{sum(r['what'] == 'review' for r in rows)} reviews; no line was changed or removed")
    return 0


# ------------------------------------------------------------------ inside a fresh Blender

def inside():
    import bpy
    import mathutils
    out, spec_path = sys.argv[sys.argv.index("--") + 1:]
    out, spec = Path(out), json.loads(Path(spec_path).read_text(encoding="utf-8"))
    bpy.ops.wm.open_mainfile(filepath=str(out / "scene.blend"), use_scripts=False)
    sc = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    rows = []
    for o in sc.objects:
        row = {"name": o.name, "type": o.type, "location": [round(v, 6) for v in o.matrix_world.translation], "scale": [round(v, 6) for v in o.scale],
               "modifiers": [m.type for m in o.modifiers], "materials": [s.material.name for s in o.material_slots if s.material],
               "parent": o.parent and o.parent.name, "collections": sorted(c.name for c in o.users_collection),
               "animated": bool(o.animation_data and o.animation_data.action)}
        if o.type == "MESH":
            row["vertices"] = len(o.data.vertices)
            row["shown_vertices"] = len(o.evaluated_get(dg).data.vertices)
        rows.append(row)
    missing = sorted({bpy.path.basename(i.filepath) for i in bpy.data.images
                      if i.source == "FILE" and i.filepath and not i.packed_file and not os.path.exists(bpy.path.abspath(i.filepath))})
    counts = {"objects": len(rows), "materials": sum(m.users > 0 for m in bpy.data.materials), "lights": sum(r["type"] == "LIGHT" for r in rows),
              "animated": sum(r["animated"] for r in rows), "shown_vertices": sum(r.get("shown_vertices", 0) for r in rows)}
    # The reviewer's own settings, whatever the maker left behind.
    r, look = sc.render, spec["render"]
    r.engine = look["engine"]
    if r.engine == "CYCLES":
        sc.cycles.samples, sc.cycles.seed, sc.cycles.device = look["samples"], spec["seed"], "CPU"
        sc.cycles.use_denoising = False
    else:
        sc.eevee.taa_render_samples = look["samples"]
    r.resolution_x, r.resolution_y, r.resolution_percentage = *look["size"], 100
    r.image_settings.file_format, r.image_settings.color_mode, r.film_transparent = "PNG", "RGB", False
    r.use_compositing = r.use_sequencer = r.use_stamp = False
    sc.view_settings.view_transform, sc.view_settings.look = look["view"], "None"
    sc.view_settings.exposure, sc.view_settings.gamma = 0, 1
    if spec["light"] != "as delivered":
        w = sc.world = bpy.data.worlds.new("review")
        w.use_nodes = True
        bg = next(n for n in w.node_tree.nodes if n.type == "BACKGROUND")
        bg.inputs[0].default_value, bg.inputs[1].default_value = (*spec["light"]["sky"], 1), spec["light"]["strength"]
        for o in sc.objects:
            if o.type == "LIGHT":
                o.hide_render = True
    images = {}
    for c in spec["cameras"]:
        data = bpy.data.cameras.new("review")
        cam = bpy.data.objects.new("review", data)
        sc.collection.objects.link(cam)
        at = mathutils.Vector(c["location"])
        cam.location = at
        cam.rotation_euler = (mathutils.Vector(c["target"]) - at).to_track_quat("-Z", "Y").to_euler()
        data.lens, data.sensor_width, data.clip_end = c["lens_mm"], 36, 10000
        sc.camera = cam
        crop = c.get("crop")
        r.use_border = r.use_crop_to_border = crop is not None
        if crop:
            r.border_min_x, r.border_min_y, r.border_max_x, r.border_max_y = crop
        sc.frame_set(c.get("frame", 1))
        r.filepath = str(out / f"{c['name']}.png")
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(r.filepath)
        px = [0.0] * len(img.pixels)
        img.pixels.foreach_get(px)
        grey = [(px[i] + px[i + 1] + px[i + 2]) / 3 for i in range(0, len(px), 4)]
        mean = sum(grey) / len(grey)
        images[c["name"]] = {"size": list(img.size), "pixels_sha256": hashlib.sha256(array.array("f", px).tobytes()).hexdigest(), "mean": round(mean, 4), "spread": round((sum((g - mean) ** 2 for g in grey) / len(grey)) ** 0.5, 4)}
        bpy.data.objects.remove(cam)
    (out / "found.json").write_text(json.dumps({"objects": rows, "counts": counts, "missing_files": missing, "images": images}, indent=1), encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="do", required=True)
    q = s.add_parser("run")
    q.add_argument("spec"), q.add_argument("folder"), q.add_argument("--exe", required=True), q.set_defaults(go=run)
    q = s.add_parser("seal")
    q.add_argument("spec"), q.add_argument("folder"), q.add_argument("--scene"), q.add_argument("--log"), q.add_argument("--arm", choices=ARMS, required=True)
    q.add_argument("--by", required=True), q.add_argument("--failed"), q.add_argument("--spent", default="{}", help='JSON, such as {"seconds": 900, "calls": 41}'), q.set_defaults(go=seal_other)
    q = s.add_parser("review")
    q.add_argument("trial"), q.add_argument("out"), q.set_defaults(go=review)
    q = s.add_parser("pair")
    q.add_argument("a"), q.add_argument("b"), q.add_argument("sheet"), q.set_defaults(go=pair)
    q = s.add_parser("vote")
    q.add_argument("sheet"), q.add_argument("--reviewer", required=True), q.add_argument("--answer", nargs="+", required=True), q.set_defaults(go=vote)
    q = s.add_parser("ledger")
    q.add_argument("ledger"), q.set_defaults(go=show_ledger)
    args = p.parse_args()
    return args.go(args)


if __name__ == "__main__":
    if "bpy" in sys.modules or ("--" in sys.argv and "-b" in sys.argv):
        inside()
    else:
        sys.exit(main())
