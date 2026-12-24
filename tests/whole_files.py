"""No tool ever leaves half a file, or half a set of files, where you would look.

If the computer stops while a file is being written, whoever opens it next must
find the earlier file or the finished new one. So a tool has to write somewhere
hidden first and move the result in. This watches the disk while real tools run
(Linux, inotify): every file that is created or written in its final place is
reported, together with the tool that did it.

    BLENDER_PATH=/path/to/blender python3 tests/whole_files.py run target/debug/blender-gpu-mcp NEW_DIR

What is allowed, and why, is in coverage/whole-files.json.
"""
import concurrent.futures
import ctypes
import json
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Suites whose tools write the most kinds of files.
SUITES = ("e2e", "video_features", "workspaces", "footage", "interchange", "editorial", "surface", "style", "rigging", "fluids", "handoff")
FEWEST = 25
MODIFY, MOVED_IN, CREATE, IS_DIR = 0x2, 0x80, 0x100, 0x40000000
HIDDEN = re.compile(r"(^|/)\.(bgmcp|preview|staging)|\.(part|tmp|blend@)$")  # Blender itself writes name.blend@ first


class Watch:
    """Every folder of a workspace, for as long as one tool runs."""
    libc = ctypes.CDLL(None, use_errno=True)

    def __init__(self, root):
        self.root, self.fd, self.at, self.direct, self.whole = root, self.libc.inotify_init1(os.O_NONBLOCK), {}, set(), set()
        for folder, dirs, _ in os.walk(root):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            self.add(folder)

    def add(self, folder):
        if HIDDEN.search(os.path.relpath(folder, self.root)) or folder in self.at.values():
            return
        n = self.libc.inotify_add_watch(self.fd, os.fsencode(folder), MODIFY | MOVED_IN | CREATE)
        assert n >= 0, os.strerror(ctypes.get_errno())
        self.at[n] = folder

    def read(self):
        while True:
            try:
                data = os.read(self.fd, 1 << 16)
            except BlockingIOError:
                return
            i = 0
            while i < len(data):
                n, mask, _, size = struct.unpack_from("iIII", data, i)
                name = os.fsdecode(data[i + 16:i + 16 + size].rstrip(b"\0"))
                i += 16 + size
                path = os.path.join(self.at.get(n, self.root), name)
                rel = os.path.relpath(path, self.root)
                if HIDDEN.search(rel):
                    continue
                if mask & IS_DIR:
                    # A folder Blender made itself was not watched yet: what is in it was written in place.
                    if mask & MOVED_IN:
                        self.whole.update(os.path.relpath(os.path.join(d, f), self.root) for d, _, fs in os.walk(path) for f in fs)
                    elif path not in self.at.values():
                        self.direct.update(os.path.relpath(os.path.join(d, f), self.root) for d, _, fs in os.walk(path) for f in fs)
                elif mask & MOVED_IN:
                    self.whole.add(rel)
                else:
                    self.direct.add(rel)

    def close(self):
        self.read()
        os.close(self.fd)


def install():
    script = sys.argv[max(i for i, a in enumerate(sys.argv) if a == "--python") + 1]
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(script))))
    from gpu_mcp_bridge import bridge, ops, outputs  # noqa: F401 - importing the bridge gathers every operation
    now = []
    mkdir = os.mkdir

    def watched_mkdir(path, *a, **k):
        mkdir(path, *a, **k)
        full = os.path.abspath(os.fspath(path))
        if now and full.startswith(now[0].root + os.sep):
            now[0].add(full)
    os.mkdir = watched_mkdir

    def wrap(name, fn):
        def run(args):
            if now:
                return fn(args)
            now.append(Watch(os.path.realpath(ops.WORKSPACE)))
            try:
                return fn(args)
            finally:
                w = now.pop()
                w.close()
                if w.direct or w.whole:
                    said = {path for path, _ in outputs.wrote()}
                    there = {f for f in w.direct | w.whole if os.path.isfile(os.path.join(w.root, f))}
                    with open(os.environ["WHOLE_OUT"], "a") as f:
                        f.write(json.dumps({"op": name, "direct": sorted(w.direct)[:12], "whole": len(w.whole), "unsaid": sorted(there - said)[:12],
                                            "made_up": sorted(said - there)[:12]}) + "\n")
        return run

    for name in list(ops.OPS):
        ops.OPS[name] = wrap(name, ops.OPS[name])


def report(path):
    allowed = json.loads((ROOT / "coverage" / "whole-files.json").read_text())
    writers, bad, wrong = set(), {}, {}
    for line in open(path):
        r = json.loads(line)
        writers.add(r["op"])
        if r["direct"]:
            bad.setdefault(r["op"], set()).update(r["direct"])
        for f in r["unsaid"] + r["made_up"]:
            wrong.setdefault(r["op"], set()).add(f)
    for op in sorted(wrong):
        print(f"  the receipt of {op} is wrong about: {', '.join(sorted(wrong[op])[:5])}")
    print(f"{len(writers)} tools wrote files, {len(bad)} of them in place: {', '.join(sorted(bad)) or 'none'}")
    for op in sorted(set(bad) - set(allowed)):
        print(f"  {op}: {', '.join(sorted(bad[op])[:5])}")
    return writers, sorted(wrong), sorted(set(bad) - set(allowed)), sorted(op for op in allowed if op in writers and op not in bad)


def run(exe, ws, *suites):
    exe, ws = os.path.abspath(exe), Path(ws).absolute()
    ws.mkdir(parents=True, exist_ok=True)

    def one(suite):
        script = ROOT / "tests" / f"{suite}.py"
        args = re.search(r"^# proof: (.*)$", script.read_text(), re.M)[1].replace("{exe}", exe).replace("{ws}", str(ws / suite)).split()
        env = {**os.environ, "TRACED_BLENDER": os.environ["BLENDER_PATH"], "BLENDER_PATH": str(ROOT / "tests" / "watched-blender.sh"),
               "WATCHED_BY": "whole_files.py", "WHOLE_OUT": str(ws / f"{suite}.jsonl")}
        with open(ws / f"{suite}.txt", "w") as log:
            code = subprocess.run([sys.executable, str(script), *args], env=env, stdout=log, stderr=log, cwd=ROOT, timeout=2400).returncode
        print(f"{suite}: exit {code}", flush=True)
        return code

    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        codes = list(pool.map(one, suites or SUITES))
    (ws / "all.jsonl").write_text("".join((ws / f"{s}.jsonl").read_text() for s in suites or SUITES if (ws / f"{s}.jsonl").exists()))
    writers, wrong, bad, stale = report(ws / "all.jsonl")
    assert not any(codes), "a suite failed while it was watched"
    assert suites or len(writers) >= FEWEST, f"only {len(writers)} tools wrote a file"
    assert wrong == [], f"a receipt names other files than the disk saw: {wrong}"
    assert bad == [], f"these write a file in its final place: {bad}"
    assert stale == [], f"explained in coverage/whole-files.json, but they move finished files in now: {stale}"
    print("WHOLE FILES OK")


if __name__ == "__main__" and "--python" in sys.argv:
    install()
elif __name__ == "__main__" and sys.argv[1] == "run":
    run(*sys.argv[2:])
