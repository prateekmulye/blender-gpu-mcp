#!/usr/bin/env python3
"""Checks for scripts/localgen.py without weights or a GPU: a fake pack, a fake
ltx-2-mlx (writes a test-pattern clip with ffmpeg) and a fake ComfyUI server.

  python3 tests/localgen_check.py
"""
# proof: 

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import localgen  # noqa: E402

FAILS = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def frames_of(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                          "stream=nb_read_frames", "-of", "csv=p=0", path], capture_output=True, text=True)
    return int(out.stdout.strip() or 0)


def make_pack(ws, shot="S01", n=96, seq=True):
    d = os.path.join(ws, "handoff", shot)
    os.makedirs(d, exist_ok=True)
    files = []
    for kind, name, frame in (("beauty", "beauty_start.png", 1), ("beauty", "beauty_end.png", n),
                              ("clay", "clay_start.png", 1)):
        p = os.path.join(d, name)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180", "-frames:v", "1", p],
                       check=True)
        files.append({"path": os.path.relpath(p, ws), "kind": kind, "frame": frame, "sha256": sha(p)})
    if seq:
        p = os.path.join(d, "edges.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180:r=24",
                        "-frames:v", str(n), "-pix_fmt", "yuv420p", p], check=True)
        files.append({"path": os.path.relpath(p, ws), "kind": "edges_video", "frames": n, "sha256": sha(p)})
    m = {"schema": "bgmcp.handoff/1", "shot": shot, "frames": [1, n], "fps": 24.0, "width": 1280, "height": 720,
         "prompt_facts": {"camera_move": "steady push in (1.20 m)", "lens": "85 mm"}, "files": files}
    with open(os.path.join(d, "handoff.json"), "w") as f:
        json.dump(m, f)
    return m


FAKE_LTX = r'''#!/usr/bin/env python3
import json, subprocess, sys
a = sys.argv[1:]
json.dump(a, open(sys.argv[0] + ".args.json", "w"))
out = a[a.index("-o") + 1]; f = a[a.index("-f") + 1]
w = a[a.index("-W") + 1]; h = a[a.index("-H") + 1]
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s={w}x{h}:r=24",
                "-frames:v", f, "-pix_fmt", "yuv420p", out], check=True)
'''


class Comfy(BaseHTTPRequestHandler):
    uploads, prompts = [], []

    def log_message(self, *a):
        pass

    def _json(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/upload/image":
            name = body.split(b'filename="')[1].split(b'"')[0].decode()
            Comfy.uploads.append(name)
            self._json({"name": name, "subfolder": "", "type": "input"})
        elif self.path == "/prompt":
            Comfy.prompts.append(json.loads(body)["prompt"])
            self._json({"prompt_id": "p1"})

    def do_GET(self):
        if self.path.startswith("/history/"):
            self._json({"p1": {"status": {"status_str": "success", "completed": True},
                               "outputs": {"9": {"gifs": [{"filename": "out.mp4", "subfolder": "", "type": "output"}]}}}})
        elif self.path.startswith("/view?"):
            b = open(Comfy.video, "rb").read()
            self.send_response(200)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)


class Gradio(BaseHTTPRequestHandler):
    uploads, calls = [], []

    def log_message(self, *a):
        pass

    def _send(self, b, ctype="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/gradio_api/upload":
            name = body.split(b'filename="')[1].split(b'"')[0].decode()
            Gradio.uploads.append(name)
            self._send(json.dumps([f"/tmp/gradio/{name}"]).encode())
        elif self.path == "/gradio_api/call/run":
            Gradio.calls.append(json.loads(body)["data"])
            self._send(b'{"event_id":"e1"}')

    def do_GET(self):
        host = f"http://127.0.0.1:{self.server.server_port}"
        if self.path == "/gradio_api/call/run/e1":
            res = [{"video": {"path": "/tmp/gradio/o.mp4", "url": f"{host}/gradio_api/file=/tmp/gradio/o.mp4"}},
                   "prompt used", 42, "49 frames (2.04s)"]
            self._send(("event: generating\ndata: null\n\nevent: complete\ndata: " + json.dumps(res) + "\n\n").encode(),
                       "text/event-stream")
        elif self.path.startswith("/gradio_api/file="):
            self._send(open(Gradio.video, "rb").read(), "video/mp4")


def main():
    if not shutil.which("ffmpeg"):
        print("SKIP localgen checks: ffmpeg not on PATH")
        return 0
    ws = tempfile.mkdtemp(prefix="bgmcp-localgen-")
    make_pack(ws)
    fake = os.path.join(ws, "bin", "ltx-2-mlx")
    os.makedirs(os.path.dirname(fake))
    with open(fake, "w") as f:
        f.write(FAKE_LTX)
    os.chmod(fake, 0o755)
    base = ["--workspace", ws, "-p", "the keeper ties a knot", "--ltx", fake, "--model", ws]

    check(localgen.ltx_frames(96) == 97 and localgen.ltx_frames(97) == 97 and localgen.ltx_frames(1) == 9,
          "frame counts round up to 8k+1")
    check(localgen.fit_size(1280, 720, 768) == (768, 448), "16:9 at 768 long side -> 768x448")
    check(localgen.fit_size(720, 1280, 768) == (448, 768), "9:16 keeps its orientation")

    # keyframes through the fake ltx-2-mlx
    rc = localgen.main(["run", "S01", *base, "--tag", "v1"])
    out = os.path.join(ws, "gen", "S01_v1.mp4")
    args = json.load(open(fake + ".args.json"))
    check(rc == 0 and os.path.isfile(out), "keyframes run writes gen/S01_v1.mp4")
    check(args[:2] == ["generate", "--distilled"] and args.count("--image") == 2, "two keyframes, distilled")
    check(args[args.index("-f") + 1] == "97", "asks for 97 frames for a 96-frame shot")
    i = [k for k, v in enumerate(args) if v == "--image"][1]
    check(args[i + 2] == "95", "end frame pinned at index 95 (the pack's last frame)")
    check("Camera: steady push in (1.20 m). 85 mm lens." in args[args.index("-p") + 1], "camera facts in the prompt")
    check(frames_of(out) == 96, "output trimmed back to the pack's 96 frames")
    side = json.load(open(os.path.join(ws, "gen", "S01_v1.json")))
    check(side["sha256"] == sha(out) and side["next"][0]["tool"] == "plate_ingest", "sidecar has hash and next steps")
    check("workspace" not in side, "sidecar does not leak the absolute workspace")

    # control mode
    check(localgen.main(["run", "S01", *base, "--mode", "control", "--dry-run"]) == 2, "control without --lora refused")
    lora = os.path.join(ws, "union.safetensors")
    open(lora, "w").close()
    rc = localgen.main(["run", "S01", *base, "--lora", lora, "--tag", "c1"])
    args = json.load(open(fake + ".args.json"))
    check(rc == 0 and args[0] == "ic-lora" and "--video-conditioning" in args, "auto picks IC-LoRA control with --lora")
    check(args[args.index("--video-conditioning") + 1].endswith("edges.mp4"), "edges control video sent")

    # integrity
    end = os.path.join(ws, "handoff", "S01", "beauty_end.png")
    with open(end, "ab") as f:
        f.write(b"x")
    check(localgen.main(["run", "S01", *base, "--dry-run"]) == 2, "a changed pack file is refused (SHA-256)")
    make_pack(ws)
    m = json.load(open(os.path.join(ws, "handoff", "S01", "handoff.json")))
    m["files"][0]["path"] = "../../etc/passwd"
    json.dump(m, open(os.path.join(ws, "handoff", "S01", "handoff.json"), "w"))
    check(localgen.main(["plan", "S01", *base]) == 2, "manifest paths outside the workspace refused")
    check(localgen.main(["plan", "../x", *base]) == 2, "shot name traversal refused")
    make_pack(ws)
    check(localgen.main(["plan", "S01", *base, "--max-frames", "49"]) == 2, "shots longer than --max-frames refused")

    # ComfyUI
    wf = {"3": {"inputs": {"text": "{{prompt}}", "w": "{{width}}", "h": "{{height}}", "n": "{{frames}}",
                           "img": "{{start_image}}", "last": "{{end_image}}", "seed": "{{seed}}"}}}
    wfp = os.path.join(ws, "wf.json")
    json.dump(wf, open(wfp, "w"))
    cbase = ["--workspace", ws, "-p", "a knot", "--runner", "comfyui", "--workflow", wfp]
    check(localgen.main(["run", "S01", *cbase, "--comfy-url", "http://192.0.2.7:8188", "--dry-run"]) == 2,
          "remote ComfyUI refused without --allow-remote")
    json.dump({"1": {"inputs": {"v": "{{control_video}}"}}}, open(os.path.join(ws, "bad.json"), "w"))
    check(localgen.main(["run", "S01", "--workspace", ws, "-p", "x", "--runner", "comfyui", "--mode", "keyframes",
                         "--workflow", os.path.join(ws, "bad.json"), "--dry-run"]) == 2,
          "a placeholder the shot can't fill is refused")
    Comfy.video = out
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Comfy)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    rc = localgen.main(["run", "S01", *cbase, "--comfy-url", f"http://127.0.0.1:{srv.server_port}",
                        "--tag", "comfy1", "--poll", "0.05"])
    srv.shutdown()
    sent = Comfy.prompts[-1]["3"]["inputs"] if Comfy.prompts else {}
    check(rc == 0 and os.path.isfile(os.path.join(ws, "gen", "S01_comfy1.mp4")), "ComfyUI run downloads the video")
    check(sent.get("w") == 768 and sent.get("n") == 97 and sent.get("seed") == 42, "numbers keep their type")
    check(sent.get("img") == "beauty_start.png" and sorted(Comfy.uploads) == ["beauty_end.png", "beauty_start.png"],
          "frames uploaded and referenced by name")

    # Hugging Face Space over the Gradio API
    Gradio.video = out
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Gradio)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    check(localgen.main(["run", "S01", "--workspace", ws, "-p", "x", "--runner", "space",
                         "--space", "http://192.0.2.7"]) == 2, "a Space URL that is not *.hf.space or local is refused")
    rc = localgen.main(["run", "S01", "--workspace", ws, "-p", "a knot", "--runner", "space", "--space", url,
                        "--tag", "space1"])
    srv.shutdown()
    data = Gradio.calls[-1] if Gradio.calls else []
    check(rc == 0 and os.path.isfile(os.path.join(ws, "gen", "S01_space1.mp4")), "Space run downloads the video")
    check(Gradio.uploads == ["beauty_start.png"], "only the start frame is uploaded")
    check(data[:1] and data[1].get("path") == "/tmp/gradio/beauty_start.png" and data[2:5] == [832, 1472, 4.0],
          "Space gets the uploaded frame, 832 short side at 16:9 and the shot's 4 s")
    check(localgen.main(["run", "S01", "--workspace", ws, "-p", "x", "--runner", "space", "--space", url,
                         "--mode", "control", "--lora", lora, "--dry-run"]) == 2, "Space runner refuses control mode")

    # Shipped Wan 2.2 Fun Control workflow against the real Blender-made fixture pack (Kaggle notebook path)
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    fx = os.path.join(ws, "fixture")
    shutil.copytree(os.path.join(repo, "tests", "fixtures", "pack"), fx)
    shipped = os.path.join(repo, "scripts", "workflows", "wan22_fun_control_5b.json")
    for kind in ("edges", "depth"):
        check(localgen.main(["run", "S01", "--workspace", fx, "-p", "a knot", "--runner", "comfyui",
                             "--workflow", shipped, "--mode", "control", "--control", kind, "--dry-run"]) == 0,
              f"shipped Wan workflow fills from the fixture pack ({kind})")
    nb = json.load(open(os.path.join(repo, "scripts", "kaggle", "localgen_wan_control.ipynb")))
    check(nb.get("nbformat") == 4 and any(c["cell_type"] == "code" for c in nb["cells"]), "Kaggle notebook parses")

    shutil.rmtree(ws)
    print(f"LOCALGEN {'FAIL' if FAILS else 'PASS'} ({len(FAILS)} failed)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
