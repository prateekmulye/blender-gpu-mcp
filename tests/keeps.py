"""Does a tool change something nobody asked for?

An artist sets up a camera, a material or a light. Then an AI changes one
setting. Everything else must stay. This finds tools that quietly put the
settings they were not given back to a default.

It rides along with any test run. After each call that set something, it makes
a throwaway copy of the running Blender and repeats the call there with one
setting at a time, at the value it already has. Nothing may change. (A call
that adds or accumulates something changes the scene even when repeated in
full, so it is not a setter and is left out.)

    BLENDER_PATH=/path/to/blender python3 tests/keeps.py run target/debug/blender-gpu-mcp /tmp/new-folder

runs the suites that between them use every setting tool, and fails when a tool
lost something that is not explained in coverage/keeps.json. Those suites may
fail while the copies slow them down. They are judged when they run on their
own. For one suite, set TRACED_BLENDER, KEEPS_OUT and KEEPS_CARDS (the output of
`blender-gpu-mcp catalog`), use tests/keeps-blender.sh as BLENDER_PATH, and read
the result with `python3 tests/keeps.py KEEPS_OUT`. Needs Linux or macOS (os.fork)."""
# proof: run {exe} {ws}
import json
import os
import re
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from trace_effects import CACHES, digest  # noqa: E402

# Settings that say which thing is meant. They are always repeated.
NAMES = {"name", "names", "object", "objects", "target", "targets", "scene", "armature", "material", "kind", "action", "do", "mode", "type", "layer", "slot",
         "modifier", "strip", "tree", "path", "output", "bone", "bones", "collection", "group", "camera", "track", "clip", "movie", "file", "channel",
         "constraint", "op", "id", "rig", "source", "on", "prop", "preset", "crowd", "cell", "terrain", "vehicle", "body", "shape", "key", "index", "view_layer"}
PER_OP = 6
# Between them these use every tool that sets something.
SUITES = ("video_features", "workspaces", "rigging", "motion", "destruct", "fluids")
FEWEST = 30


def quiet(k):
    return any(c in k for c in CACHES)


def near(a, b):
    """The same number after a trip through single precision."""
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(near(x, y) for x, y in zip(a, b))
    if isinstance(a, float) and isinstance(b, (float, int)) and not isinstance(b, bool):
        return abs(a - b) <= 1e-6 * max(1.0, abs(a))
    return a == b


def differs(a, b):
    out = []
    for k in sorted(set(a) | set(b)):
        x, y = a.get(k), b.get(k)
        if x == y or quiet(k):
            continue
        if x is None or y is None:
            out.append([("+" if x is None else "-") + k, None, None])
            continue
        was = {p[0]: p[1:] for p in x}
        now = {p[0]: p[1:] for p in y}
        for p in sorted(set(was) | set(now)):
            if repr(was.get(p)) != repr(now.get(p)) and not quiet(k + p) and not near(was.get(p), now.get(p)):
                out.append([k + p, repr(was.get(p))[:80], repr(now.get(p))[:80]])
    return out


def install():
    script = sys.argv[max(i for i, a in enumerate(sys.argv) if a == "--python") + 1]
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(script))))
    import bpy
    from gpu_mcp_bridge import bridge, ops  # noqa: F401 - importing the bridge gathers every operation
    need = {}
    for c in json.load(open(os.environ["KEEPS_CARDS"])):
        need.setdefault(c["tool"], {k for k, v in c["args"].items() if v["required"]})
    need["delete"], need["join"] = need["delete_object"], need["join_objects"]
    done = {}

    def copy_of_blender(fn, args, before):
        """Run the call in a throwaway process. None when it was refused or did not come back."""
        r, w = os.pipe()
        pid = os.fork()
        if pid == 0:
            try:
                os.close(r)
                try:
                    fn(json.loads(json.dumps(args)))
                    bpy.context.view_layer.update()
                    said = differs(before, digest())[:30]
                except Exception as e:  # noqa: BLE001 - a refusal is a fine answer
                    said = str(e)[:200]
                os.write(w, json.dumps(said).encode()[:60000])
            finally:
                os._exit(0)
        os.close(w)
        os.set_blocking(r, False)
        got, end = b"", time.monotonic() + 15
        while time.monotonic() < end:
            try:
                part = os.read(r, 65536)
                if not part:
                    break
                got += part
            except BlockingIOError:
                time.sleep(0.005)
        else:
            os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        os.close(r)
        try:
            return json.loads(got)
        except ValueError:
            return None

    def wrap(name, fn):
        def run(args):
            args_in = json.loads(json.dumps(args))
            out = fn(args)
            free = [k for k in args_in if k not in need.get(name, ()) and k not in NAMES]
            sig = (name, tuple(sorted(args_in)))
            if name not in need or len(free) < 2 or sig in done or sum(k[0] == name for k in done) >= PER_OP:
                return out
            done[sig] = True
            bpy.context.view_layer.update()
            before = digest()
            again = copy_of_blender(fn, args_in, before)
            row = {"op": name, "args": args_in, "again": again if again is None or isinstance(again, str) else again[:4], "lost": {}, "refused": {}}
            if again == []:
                keep = {k: v for k, v in args_in.items() if k not in free}
                for k in free:
                    said = copy_of_blender(fn, {**keep, k: args_in[k]}, before)
                    row["refused" if isinstance(said, str) else "lost"][k] = said
            with open(os.environ["KEEPS_OUT"], "a") as f:
                f.write(json.dumps(row) + "\n")
            return out
        return run

    for name in list(ops.OPS):
        ops.OPS[name] = wrap(name, ops.OPS[name])


def report(path):
    known = json.loads((ROOT / "coverage" / "keeps.json").read_text())
    ops, lost = {}, {}
    for line in open(path):
        r = json.loads(line)
        ops.setdefault(r["op"], []).append(r["again"] == [])
        for k, what in r["lost"].items():
            for where, was, now in what or []:
                lost.setdefault(r["op"], {}).setdefault(k, []).append(f"{where}: {was} became {now}" if was is not None else where)
    setters = sorted(o for o, s in ops.items() if any(s))
    print(f"{len(ops)} operations tried, {len(setters)} of them set things and were asked one setting at a time")
    bad = {o: v for o, v in lost.items() if o not in known}
    for o in sorted(bad):
        for k, what in sorted(bad[o].items()):
            print(f"  {o} with only {k} also changed {len(what)}: " + "; ".join(what[:3]))
    return setters, sorted(bad), sorted(o for o in known if o in setters and o not in lost)


def run(exe, ws):
    exe, ws = os.path.abspath(exe), Path(ws).absolute()
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "cards.json").write_text(subprocess.run([exe, "catalog"], capture_output=True, text=True, check=True).stdout)

    def one(suite):
        script = ROOT / "tests" / f"{suite}.py"
        args = re.search(r"^# proof: (.*)$", script.read_text(), re.M)[1].replace("{exe}", exe).replace("{ws}", str(ws / suite)).split()
        env = {**os.environ, "TRACED_BLENDER": os.environ["BLENDER_PATH"], "BLENDER_PATH": str(ROOT / "tests" / "keeps-blender.sh"),
               "KEEPS_OUT": str(ws / f"{suite}.jsonl"), "KEEPS_CARDS": str(ws / "cards.json")}
        with open(ws / f"{suite}.txt", "w") as log:
            try:
                subprocess.run([sys.executable, str(script), *args], env=env, stdout=log, stderr=log, cwd=ROOT, timeout=2400)
            except subprocess.TimeoutExpired:
                print(f"  {suite} was stopped after 40 minutes; what it tried until then counts")

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, SUITES))
    rows = "".join((ws / f"{s}.jsonl").read_text() for s in SUITES if (ws / f"{s}.jsonl").exists())
    (ws / "keeps.jsonl").write_text(rows)
    setters, lost, stale = report(ws / "keeps.jsonl")
    assert len(setters) >= FEWEST, f"only {len(setters)} tools were tried one setting at a time"
    assert lost == [], f"these change what they were not asked to change: {lost}"
    assert stale == [], f"explained in coverage/keeps.json, but they keep everything now: {stale}"
    print("KEEPS OK")


if __name__ == "__main__" and "--python" in sys.argv:
    install()
elif __name__ == "__main__" and sys.argv[1] == "run":
    run(*sys.argv[2:4])
elif __name__ == "__main__":
    _, lost, stale = report(sys.argv[1])
    sys.exit(1 if lost or stale else print("KEEPS OK"))
