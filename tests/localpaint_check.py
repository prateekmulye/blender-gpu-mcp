#!/usr/bin/env python3
"""Checks for scripts/localpaint.py without weights or a GPU: a small made-up pack and a
fake ComfyUI server that hands back a picture of the size it was asked for.

  python3 tests/localpaint_check.py
"""
# proof: 

import contextlib
import io
import json
import os
import re
import struct
import sys
import tempfile
import threading
import urllib.parse
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import localpaint  # noqa: E402

FAILS = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


def png(w, h, rgb):
    raw = (b"\0" + bytes(rgb) * w) * h
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def make_pack(ws, name="crate"):
    d = os.path.join(ws, "surface", name)
    os.makedirs(d)
    kinds = ("depth", "current", "missing")
    views = []
    for k, words in ((1, "front view"), (2, "right side view"), (3, "back view")):
        files = {c: f"view_{k:02d}_{c}.png" for c in kinds}
        for i, f in enumerate(files.values()):
            with open(os.path.join(d, f), "wb") as h:
                h.write(png(64, 64, (k * 20, i * 40, 9)))
        views.append({"view": k, "words": words, "files": files})
    with open(os.path.join(d, "sheet_depth.png"), "wb") as h:
        h.write(png(192, 64, (1, 2, 3)))
    m = {"schema": "bgmcp.surface/1", "name": name, "views": views,
         "sheet": {"columns": 3, "rows": 1, "files": {"depth": "sheet_depth.png"}}}
    with open(os.path.join(d, "surface.json"), "w") as h:
        json.dump(m, h)
    return d


class Comfy(BaseHTTPRequestHandler):
    uploads, prompts, mode = {}, [], "good"

    def log_message(self, *_):
        pass

    def reply(self, body, kind="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/upload/image":
            name = re.search(rb'filename="([^"]+)"', body).group(1).decode()
            Comfy.uploads[name] = body.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n--", 1)[0]
            return self.reply(json.dumps({"name": name, "subfolder": ""}).encode())
        Comfy.prompts.append(json.loads(body)["prompt"])
        self.reply(json.dumps({"prompt_id": str(len(Comfy.prompts))}).encode())

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path.startswith("/history/"):
            pid = u.path.rsplit("/", 1)[1]
            if Comfy.mode == "error":
                entry = {"status": {"status_str": "error", "messages": ["out of memory"]}}
            else:
                entry = {"status": {"completed": True}, "outputs": {
                    "8": {"images": [{"filename": "peek.png", "type": "temp"}]},
                    "9": {"images": [{"filename": f"{pid}.png", "type": "output"}]}}}
            return self.reply(json.dumps({pid: entry}).encode())
        name = urllib.parse.parse_qs(u.query)["filename"][0]
        if name == "peek.png":
            return self.reply(png(8, 8, (0, 0, 0)), "image/png")
        size = Comfy.prompts[int(name[:-4]) - 1]["1"]["inputs"]
        w, h = size["width"], size["height"]
        self.reply(png(w, h // 2 if Comfy.mode == "squashed" else h, (200, 90, 40)), "image/png")


def run(ws, *args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = localpaint.main(["crate", "--workspace", ws, "-p", "weathered oak, iron bands", *args])
    return code, out.getvalue(), err.getvalue()


ws = os.path.join(tempfile.mkdtemp(prefix="bgmcp-localpaint."), "ws")
folder = make_pack(ws)
srv = ThreadingHTTPServer(("127.0.0.1", 0), Comfy)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_port}"


def workflow(name, *images):
    p = os.path.join(ws, name)
    wf = {"1": {"class_type": "EmptyLatentImage", "inputs": {"width": "{{width}}", "height": "{{height}}"}},
          "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "photo, {{prompt}}"}},
          "3": {"class_type": "KSampler", "inputs": {"seed": "{{seed}}", "steps": "{{steps}}", "cfg": "{{guidance}}"}}}
    for i, im in enumerate(images):
        wf[str(10 + i)] = {"class_type": "LoadImage", "inputs": {"image": "{{%s}}" % im}}
    with open(p, "w") as f:
        json.dump(wf, f)
    return p


depth = workflow("depth.json", "depth_image")
inpaint = workflow("inpaint.json", "depth_image", "init_image", "mask_image")
go = ["--comfy-url", url, "--poll", "0.01", "--long-side", "768"]

code, out, err = run(ws, *go, "--workflow", depth, "--tag", "a")
r = json.loads(out or "{}")
sent = Comfy.prompts[-1] if Comfy.prompts else {}
check(code == 0 and r["pictures"] == ["gen/crate_a_sheet.png"], f"sheet: one picture for all sides {err}")
check(sent["1"]["inputs"] == {"width": 768, "height": 256}, "sheet: keeps the grid's shape, numbers stay numbers")
check("front view, right side view, back view" in sent["2"]["inputs"]["text"], "sheet: the prompt names every side in order")
check(open(os.path.join(folder, "sheet_depth.png"), "rb").read() == Comfy.uploads[sent["10"]["inputs"]["image"]],
      "sheet: the pack's own depth sheet is what was sent")
check(r["next"] == [{"tool": "surface_project", "args": {"pack": "crate", "sheet": "gen/crate_a_sheet.png"}}], "sheet: next call")
check(localpaint.png_size(os.path.join(ws, "gen/crate_a_sheet.png")) == (768, 256), "sheet: takes the saved picture, not the preview")
side = json.load(open(os.path.join(ws, "gen/crate_a.json")))
check(side["pictures"][0]["sha256"] == localpaint._sha256(os.path.join(ws, "gen/crate_a_sheet.png")), "sidecar records the hash")

n = len(Comfy.prompts)
code, out, err = run(ws, *go, "--workflow", depth, "--mode", "views", "--tag", "b")
r = json.loads(out or "{}")
check(code == 0 and len(Comfy.prompts) == n + 3 and [i["view"] for i in r["next"][0]["args"]["images"]] == [1, 2, 3],
      f"views: one call per side {err}")
check("back view" in Comfy.prompts[-1]["2"]["inputs"]["text"], "views: each prompt names its own side")

code, out, err = run(ws, *go, "--workflow", inpaint, "--mode", "fill", "--view", "3", "--tag", "c")
r = json.loads(out or "{}")
got = Comfy.prompts[-1]
check(code == 0 and r["next"][0]["args"]["mode"] == "fill", f"fill: next call fills {err}")
check([Comfy.uploads[got[k]["inputs"]["image"]] for k in ("10", "11", "12")] ==
      [open(os.path.join(folder, f"view_03_{c}.png"), "rb").read() for c in ("depth", "current", "missing")],
      "fill: sends control, paint so far and missing mask of that view")

for args, says, what in (
        (["--workflow", depth, "--tag", "a"], "already exists", "never overwrites a picture"),
        (["--workflow", depth, "--mode", "fill", "--tag", "d"], "never uses", "refuses a workflow that ignores an input"),
        (["--workflow", inpaint, "--tag", "d"], "does not provide", "refuses a placeholder with nothing to fill it"),
        (["--workflow", depth, "--control", "normal", "--tag", "d"], "no normal picture", "names the missing control"),
        (["--workflow", depth, "--mode", "views", "--view", "9", "--tag", "d"], "no view 9", "refuses an unknown view"),
        (["--workflow", depth, "--tag", "../x"], "--tag", "refuses a tag that is a path"),
        (["--workflow", depth, "--comfy-url", "http://192.168.1.5:8188", "--tag", "d"], "not on this machine", "loopback only by default"),
        (["--workflow", depth, "--comfy-url", "http://localhost.example.com", "--tag", "d"], "not on this machine", "a lookalike host is not loopback"),
        (["--runner", "diffusers", "--tag", "d"], "--model", "diffusers needs a model")):
    n = len(Comfy.prompts)
    code, out, err = run(ws, *go, *args)
    check(code == 2 and says in err and len(Comfy.prompts) == n, f"{what}: {err.strip()}")
n = len(Comfy.uploads)
code, out, err = run(ws, *go, "--workflow", depth, "--tag", "e", "--dry-run")
check(code == 0 and len(Comfy.uploads) == n and not os.path.exists(os.path.join(ws, "gen/crate_e_sheet.png")), "dry run sends nothing")
Comfy.mode = "squashed"
code, out, err = run(ws, *go, "--workflow", depth, "--tag", "f")
check(code == 2 and "line up" in err, "a picture of the wrong shape is reported")
Comfy.mode = "error"
code, out, err = run(ws, *go, "--workflow", depth, "--tag", "g")
check(code == 2 and "out of memory" in err, "a server error is passed on")
with open(os.path.join(folder, "surface.json")) as f:
    m = json.load(f)
with open(os.path.join(ws, "..", "outside.png"), "wb") as f:
    f.write(png(8, 8, (0, 0, 0)))
m["sheet"]["files"]["depth"] = "../../../outside.png"
with open(os.path.join(folder, "surface.json"), "w") as f:
    json.dump(m, f)
code, out, err = run(ws, *go, "--workflow", depth, "--tag", "h")
check(code == 2 and "leaves the workspace" in err, "a pack file outside the workspace is refused")
srv.shutdown()
print(f"localpaint: {len(FAILS)} failed" if FAILS else "localpaint checks passed")
sys.exit(1 if FAILS else 0)
