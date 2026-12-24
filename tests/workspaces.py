"""What a professional does in each Blender workspace, tried through the server.

    BLENDER_PATH=... python3 tests/workspaces.py target/debug/blender-gpu-mcp [workspace or word ...]

Each task here is one of four things:
- @task  runs now and checks the result in Blender
- seen   is checked by a line of another suite
- later  is in an open pull request, so it does not count yet
- gap    is not proven, with the reason and the tools that do part of it

A task names the toolbar buttons and brushes it stands for, as Blender itself
lists them (coverage/blender.json). scripts/coverage.py fails when one of them
is on no task, so nothing can be left off the map by forgetting it. A full run
writes coverage/tasks.json. Standard library only.
"""
# proof: {exe}
import hashlib, json, math, random, struct, subprocess, sys, tempfile, time, traceback, wave, zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ws = Path(tempfile.mkdtemp(prefix="bgmcp-workspaces-"))
exe, only = sys.argv[1], [w.lower() for w in sys.argv[2:]]
p = subprocess.Popen([exe, "serve", "--workspace", str(ws), "--toolsets", "all"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
n, used, rows, fails = 0, [], [], []


def T(name, /, **args):
    global n
    n += 1
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": "tools/call", "params": {"name": name, "arguments": args}}) + "\n")
    p.stdin.flush()
    while True:
        m = json.loads(p.stdout.readline())
        if m.get("id") == n:
            break
    text = m["result"]["content"][0]["text"]
    assert not m["result"]["isError"], f"{name} {args}: {text}"
    assert "Blender restarted" not in text and "Blender closed" not in text, f"{name} {args}: {text[:300]}"
    if name not in used and name not in ("reset_scene", "describe", "list_objects"):
        used.append(name)
    return json.JSONDecoder().raw_decode(text)[0] if text.startswith("{") else text  # a note may follow the answer


def op(op_id, objects=(), in_mode="OBJECT", select=None, data=None, **props):
    args = {"op": op_id, "objects": list(objects), "mode": in_mode, "props": props}
    if select:
        args["select"] = select
    if data:
        args["data"] = data
    return T("run_op", **args)


def val(target, prop):
    return T("describe", target=target, props=[prop])["props"][prop]["value"]


def column(target, prop):
    """One setting of every item in a list."""
    return T("describe", target=target, props=[prop])["values"][prop]


def put(target, **props):
    return T("set_props", target=target, props=props)


def info(name):
    return T("mesh_info", object=name)


def names():
    return {o["name"]: o for o in T("list_objects", limit=200)["objects"]}


def near(a, b, tol=0.01):
    a, b = (a, b) if isinstance(a, (list, tuple)) else ([a], [b])
    assert len(a) == len(b) and all(abs(x - y) <= tol for x, y in zip(a, b)), (a, b)


def cube(name="Cube", **kw):
    T("add_primitive", kind="cube", name=name, **{"size": 2, **kw})
    return name


def rig():
    T("armature_new", name="Rig", bones=[{"name": "Upper", "head": [0, 0, 0], "tail": [0, 0, 1]}, {"name": "Lower", "head": [0, 0, 1], "tail": [0, 0.1, 2], "parent": "Upper", "connect": True}])


def slide():
    """A cube that moves 10 m along X from frame 1 to 21."""
    cube()
    T("keyframe", name="Cube", frame=1, location=[0, 0, 0])
    T("keyframe", name="Cube", frame=21, location=[10, 0, 0])


def x_at(frame, name="Cube"):
    put("scene", frame_current=frame)
    return val(f"objects/{name}", "location")[0]


def pixels(name):
    """An 8 or 16 bit PNG as rows of pixels, each a tuple of channels from 0 to 1."""
    raw = (ws / name).read_bytes()
    at, body = 8, b""
    while at < len(raw):
        size, kind = struct.unpack(">I4s", raw[at:at + 8])
        if kind == b"IHDR":
            w, h, depth, color = struct.unpack(">IIBB", raw[at + 8:at + 18])
        elif kind == b"IDAT":
            body += raw[at + 8:at + 8 + size]
        at += size + 12
    ch, wide = {0: 1, 2: 3, 4: 2, 6: 4}[color], depth // 8
    data, step, stride, last, rows = zlib.decompress(body), ch * wide, w * ch * wide, None, []
    last = bytearray(stride)
    for y in range(h):
        f, line = data[y * (stride + 1)], bytearray(data[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a, b, c = (line[i - step] if i >= step else 0), last[i], (last[i - step] if i >= step else 0)
            near_ = min((a, b, c), key=lambda v: abs(a + b - c - v))
            line[i] = (line[i] + (0, a, b, (a + b) // 2, near_)[f]) & 255
        last = line
        rows.append([tuple(line[x * step + k * wide] / 255 for k in range(ch)) for x in range(w)])
    return rows


def spread(name):
    """How much a picture varies: 0 for one flat colour."""
    flat = [sum(p[:3]) / 3 for row in pixels(name) for p in row]
    return max(flat) - min(flat)


def still(name="still.png", **kw):
    T("render", output=name, **{"width": 64, "height": 48, "engine": "eevee", "samples": 1, **kw})
    return name


def task(where, title, *covers):
    def add(fn):
        rows.append({"workspace": where, "task": title, "covers": list(covers), "fn": fn})
        return fn
    return add


def seen(where, title, test, line, tools, *covers):
    rows.append({"workspace": where, "task": title, "covers": list(covers), "state": "proven", "tools": tools, "test": test, "line": line})


def later(where, title, pr, tool, *covers):
    rows.append({"workspace": where, "task": title, "covers": list(covers), "state": "in a pull request", "pr": pr, "tools": [tool]})


def gap(where, title, why, *covers, partly=(), untested=()):
    """A task that is not proven. `partly` names tools that do some of it; `untested` names tools that exist but could not run here."""
    row = {"workspace": where, "task": title, "covers": list(covers), "state": "missing", "why": why}
    rows.append(row | ({"partly": list(partly)} if partly else {}) | ({"untested": list(untested)} if untested else {}))


for part in sorted((ROOT / "tests" / "workspaces").glob("*.py")):
    exec(compile(part.read_text(), str(part), "exec"))

for row in rows:
    fn = row.pop("fn", None)
    if only and not any(w in f"{row['workspace']} {row['task']}".lower() for w in only):
        row["skipped"] = True
        continue
    if fn is None:
        continue
    used.clear()
    try:
        T("reset_scene")
        used.clear()
        fn()
        row.update(state="proven", tools=list(used), test="tests/workspaces.py")
    except Exception as e:
        row["state"] = "failed"
        where = traceback.extract_tb(e.__traceback__)
        at = next((f"{Path(f.filename).name}:{f.lineno}" for f in reversed(where) if "workspaces/" in f.filename), "?")
        fails.append(f"FAIL {row['workspace']} / {row['task']} ({at}): {str(e)[:330]}")
        print(fails[-1], flush=True)
        if p.poll() is not None:
            sys.exit("the server stopped")
p.stdin.close()
p.wait(30)
ran = [r for r in rows if not r.get("skipped")]
print(f"{sum(r['state'] == 'proven' for r in ran)} proven, {sum(r['state'] == 'in a pull request' for r in ran)} in pull requests, "
      f"{sum(r['state'] == 'missing' for r in ran)} missing, {len(fails)} failed")
if fails:
    sys.exit(1)
if not only:
    h = hashlib.sha256()
    for part in sorted((ROOT / "tests" / "workspaces").glob("*.py")):
        h.update(part.read_bytes())
    (ROOT / "coverage" / "tasks.json").write_text(json.dumps({"source": h.hexdigest(), "tasks": rows}, indent=1) + "\n")
