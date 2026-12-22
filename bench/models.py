"""Can a given AI model really drive this server? Twenty small jobs, each
checked by measuring the Blender scene afterwards, never by asking the model.

    BLENDER_PATH=... python3 bench/models.py --exe target/release/blender-gpu-mcp \
        --url http://127.0.0.1:8080/v1 --model my-model --mode compact --out result.json

Works with anything that serves the OpenAI chat API with tool calls (llama.cpp,
Ollama, LM Studio, vLLM, hosted providers). The key, if one is needed, is read
from BENCH_API_KEY. Hosted models cost money: this makes up to 14 calls per job.
This is a separate script; the server itself never talks to a model.
Standard library only.
"""
# proof: --exe {exe} --selftest
import argparse, json, math, os, shutil, subprocess, tempfile, time, urllib.request

TURNS = 14
ap = argparse.ArgumentParser()
ap.add_argument("--exe", required=True)
ap.add_argument("--url", default="http://127.0.0.1:8080/v1")
ap.add_argument("--model", default="local")
ap.add_argument("--mode", choices=["default", "compact"], default="compact")
ap.add_argument("--tasks", default="", help="comma-separated names; default all")
ap.add_argument("--label", default="")
ap.add_argument("--out", default="")
ap.add_argument("--think", action="store_true", help="leave the model's reasoning mode on")
ap.add_argument("--verbose", action="store_true")
ap.add_argument("--selftest", action="store_true", help="check the checks; no model needed")
opt = ap.parse_args()


class Server:
    def __init__(self):
        self.ws = tempfile.mkdtemp(prefix="bgmcp-bench-")
        extra = ["--compact"] if opt.mode == "compact" else []
        self.p = subprocess.Popen([opt.exe, "serve", "--workspace", self.ws, *extra], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.n = 0
        init = self.rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "bench", "version": "0"}})
        self.instructions = init["result"]["instructions"]

    def rpc(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}) + "\n")
        self.p.stdin.flush()
        while True:
            m = json.loads(self.p.stdout.readline())
            if m.get("id") == self.n:
                return m

    def call(self, tool, args):
        """(ok, text) as a client would show it to the model."""
        m = self.rpc("tools/call", {"name": tool, "arguments": args})
        if "error" in m:
            return False, m["error"]["message"]
        r = m["result"]
        return not r["isError"], "\n".join(c.get("text", "(picture)") for c in r["content"])

    def must(self, tool, /, **args):
        ok, text = self.call(tool, args)
        assert ok, f"{tool}: {text}"
        return json.loads(text)

    def tools(self):
        return [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["inputSchema"]}}
                for t in self.rpc("tools/list")["result"]["tools"]]

    def close(self):
        self.p.stdin.close()
        try:
            self.p.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.p.kill()
        shutil.rmtree(self.ws, ignore_errors=True)


# ------------------------------------------------------------ measuring

def objects(s, kind=None):
    return [o for o in s.must("list_objects")["objects"] if kind in (None, o["type"])]


def box(s, name):
    """World bounds from the finished mesh, modifiers included."""
    b = s.must("mesh_info", object=name)
    return b["bounds_min"], b["bounds_max"]


def near(a, b, tol):
    return abs(a - b) <= tol


def at(s, name, frame):
    """World position at a frame, parents and constraints included."""
    s.must("set_props", target="scene", props={"frame_current": frame})
    m = s.must("describe", target=f"objects/{name}", props=["matrix_world"])["props"]["matrix_world"]["value"]
    return [m[i][3] for i in range(3)]


def red_box(s):
    lo, hi = box(s, "Box")
    mat = next(o for o in objects(s) if o["name"] == "Box")["materials"]
    if not mat:
        return False
    nodes = s.must("describe", target=f"materials/{mat[0]}/node_tree/nodes/Principled BSDF/inputs/Base Color", props=["default_value"])
    r, g, b = nodes["props"]["default_value"]["value"][:3]
    return all(near(h - l, 2, 0.02) for l, h in zip(lo, hi)) and near(lo[2], 0, 0.02) and r > 0.4 and max(g, b) < 0.25


def stacked(s):
    _, top = box(s, "Block")
    lo, hi = box(s, "Ball")
    return near(lo[2], top[2], 0.03) and near((lo[0] + hi[0]) / 2, 0, 0.1) and near((lo[1] + hi[1]) / 2, 0, 0.1)


def on_table(s):
    _, top = box(s, "Table")
    lo, hi = box(s, "Vase")
    return near(lo[2], top[2], 0.02) and near(hi[2] - lo[2], 0.5, 0.02) and abs(lo[0]) < 1 and abs(lo[1]) < 1


def fence(s):
    posts = objects(s, "MESH")
    if len(posts) == 5:
        sizes = [[h - l for l, h in zip(*box(s, o["name"]))] for o in posts]
        xs = sorted(sum(b[0] for b in box(s, o["name"])) / 2 for o in posts)
        return all(near(z[0], 0.1, 0.02) and near(z[2], 1, 0.05) for z in sizes) and all(near(b - a, 1, 0.02) for a, b in zip(xs, xs[1:]))
    if len(posts) != 1:  # one mesh is fine if an array or a join made five of it
        return False
    if "ARRAY" not in posts[0]["modifiers"] and s.must("mesh_info", object=posts[0]["name"])["verts"] < 40:
        return False
    lo, hi = box(s, posts[0]["name"])
    return 4 < hi[0] - lo[0] < 5.01


def slide(s):
    a, b, mid = at(s, "Ball", 1), at(s, "Ball", 48), at(s, "Ball", 24)
    return near(a[0], -3, 0.01) and near(b[0], 3, 0.01) and -2 < mid[0] < 2


def picture(s):
    path = os.path.join(s.ws, "renders", "view.png")
    if not os.path.isfile(path):
        return False
    with open(path, "rb") as f:
        head = f.read(24)
    return head[:4] == b"\x89PNG" and int.from_bytes(head[16:20], "big") == 320 and any(o["type"] == "LIGHT" for o in objects(s))


def orbit(s):
    """The camera is on opposite sides of the statue a half turn apart, at one distance."""
    cams = objects(s, "CAMERA")
    if not cams:
        return False
    p = [at(s, cams[0]["name"], f) for f in (1, 13, 25, 37)]
    far = [math.hypot(x, y) for x, y, _ in p]
    opposite = all(near(a[0], -b[0], 0.15 * far[0]) and near(a[1], -b[1], 0.15 * far[0]) for a, b in ((p[0], p[2]), (p[1], p[3])))
    return min(far) > 1 and max(far) - min(far) < 0.1 * max(far) and opposite


def falls(s):
    s.must("bake_physics", frames=[1, 40])
    return at(s, "Crate", 1)[2] > 3.5 and near(at(s, "Crate", 40)[2], 0.5, 0.1)


def lettering(s):
    """Live text that says HELLO and has depth, or that text turned into a solid mesh."""
    for o in objects(s, "FONT"):
        body = s.must("describe", target=f"objects/{o['name']}/data", props=["body", "extrude"])["props"]
        if body["body"]["value"].strip().upper() == "HELLO" and body["extrude"]["value"] > 0:
            return True
    # A mesh no longer knows its letters, so take them from the session's own log of calls.
    with open(os.path.join(s.ws, ".bgmcp", "journal.jsonl"), encoding="utf-8") as f:
        steps = [json.loads(line) for line in f]
    typed = {c["args"]["name"] for c in steps if c["tool"] == "text_new" and c["args"].get("text", "").strip().upper() == "HELLO"}
    for o in objects(s, "MESH"):
        if o["name"] in typed:
            lo, hi = box(s, o["name"])
            thin, _, wide = sorted(h - l for l, h in zip(lo, hi))
            return thin > 0.001 and wide > 2 * thin
    return False


def hole(s):
    """Same outside size, and one tunnel: a closed solid with a hole through it
    has as many vertices and faces together as it has edges."""
    lo, hi = box(s, "Wall")
    m = s.must("mesh_info", object="Wall")
    cut = m["watertight"] and m["verts"] - m["edges"] + m["faces"] == 0
    for mod in next(o for o in objects(s) if o["name"] == "Wall")["modifiers"] if not cut else []:
        d = s.must("describe", target=f"objects/Wall/modifiers/{mod}")["props"]
        cut = cut or d.get("operation", {}).get("value") == "DIFFERENCE" and bool(d["object"]["value"])
    return near(hi[0] - lo[0], 4, 0.05) and near(hi[2] - lo[2], 3, 0.05) and cut


def sea(s):
    """Some surface's highest and lowest points change as time passes."""
    def heights(frame):
        s.must("set_props", target="scene", props={"frame_current": frame})
        info = {o["name"]: s.must("mesh_info", object=o["name"]) for o in objects(s, "MESH")}
        return {n: [i["bounds_min"][2], i["bounds_max"][2]] for n, i in info.items()}
    a, b = heights(1), heights(20)
    return any(a[n][1] - a[n][0] > 0.05 and a[n] != b[n] for n in a)


def game_file(s):
    path = os.path.join(s.ws, "models", "crate.glb")
    if not os.path.isfile(path):
        return False
    with open(path, "rb") as f:
        return f.read(4) == b"glTF"


def gold(s):
    mat = next(o for o in objects(s) if o["name"] == "Ring")["materials"]
    if not mat:
        return False
    def value(name):
        return s.must("describe", target=f"materials/{mat[0]}/node_tree/nodes/Principled BSDF/inputs/{name}", props=["default_value"])["props"]["default_value"]["value"]
    r, g, b = value("Base Color")[:3]
    return value("Metallic") > 0.8 and value("Roughness") < 0.45 and r > g > b and b < 0.6


def spin(s):
    """Half a turn away at half time, about the vertical axis, and moving in between."""
    def heading(frame):
        s.must("set_props", target="scene", props={"frame_current": frame})
        m = s.must("describe", target="objects/Gear", props=["matrix_world"])["props"]["matrix_world"]["value"]
        return m[0][0], m[2][2]
    a, q, b, c = heading(1), heading(13), heading(25), heading(49)
    return near(a[0], -b[0], 0.15) and near(a[0], c[0], 0.05) and near(b[1], 1, 0.02) and near(abs(q[0]), 0, 0.6)


def lamp(s):
    for o in objects(s, "LIGHT"):
        d = s.must("describe", target=f"objects/{o['name']}/data", props=["type", "color"])["props"]
        x, y, z = o["location"]
        warm = d["color"]["value"][0] > d["color"]["value"][2] + 0.05
        if d["type"]["value"] == "POINT" and abs(x) < 0.3 and abs(y) < 0.3 and 2.9 < z < 5.2 and warm:  # above its foot, middle or top
            return True
    return False


def drape(s):
    s.must("bake_physics", frames=[1, 60])
    s.must("set_props", target="scene", props={"frame_current": 60})
    lo, hi = box(s, "Sheet")
    return hi[2] - lo[2] > 0.5 and 0.9 < hi[2] < 1.4  # it started flat at 1.5; the ball's top is at 1


def rounded(s):
    lo, hi = box(s, "Crate")
    o = next(o for o in objects(s) if o["name"] == "Crate")
    more = "BEVEL" in o["modifiers"] or s.must("mesh_info", object="Crate")["verts"] >= 24
    return more and all(near(h - l, 1, 0.02) for l, h in zip(lo, hi))


def light_mesh(s):
    lo, hi = box(s, "Rock")
    return 50 < s.must("mesh_info", object="Rock")["triangles"] <= 500 and all(near(h - l, 2, 0.15) for l, h in zip(lo, hi))


def removed(s):
    return sorted(o["name"] for o in objects(s)) == ["Chair", "Floor", "Table"]


def sprites(s):
    path = os.path.join(s.ws, "sprites", "crate.png")
    data = os.path.join(s.ws, "sprites", "crate.json")
    return os.path.isfile(path) and os.path.isfile(data) and len(json.load(open(data))["frames"]) == 8


def room(s):
    s.must("add_primitive", kind="plane", name="Floor", size=10)
    s.must("add_primitive", kind="cube", name="Table", size=1, location=[0, 0, 0.5])
    s.must("add_primitive", kind="cube", name="Chair", size=0.5, location=[1, 0, 0.25])
    s.must("add_primitive", kind="cone", name="Vase", size=0.3, location=[0, 0, 1.15])


def sheet(s):
    s.must("add_primitive", kind="uv_sphere", name="Ball", size=2)
    s.must("add_primitive", kind="plane", name="Sheet", size=3, location=[0, 0, 1.5])
    s.must("mesh_edit", object="Sheet", steps=[{"op": "subdivide", "cuts": 24}])


def floor_and(kind, name, **args):
    def go(s):
        s.must("add_primitive", kind="plane", name="Floor", size=20)
        s.must("add_primitive", kind=kind, name=name, **args)
    return go


def table(s):
    s.must("add_primitive", kind="cube", name="Table", size=1, scale=[2, 2, 0.8], location=[0, 0, 0.4])
    s.must("add_primitive", kind="cylinder", name="Vase", size=0.5, location=[3, 0, 2])


TASKS = {
    "red-box": ("Add a cube named Box that is 2 meters wide, sits on the ground (its bottom at z = 0) at the center, and is red.", None, red_box),
    "stack": ("There is a cube named Block on the floor. Add a sphere named Ball, 1 meter wide, resting exactly on top of Block.",
              floor_and("cube", "Block", size=2, location=[0, 0, 1]), stacked),
    "put-on-table": ("Move the Vase so it stands on the Table. Do not change its size.", table, on_table),
    "fence": ("Make a row of 5 fence posts along the x axis, 1 meter apart. Each post is a thin box 0.1 m wide and 1 m tall.", None, fence),
    "slide": ("Animate the Ball so it slides from x = -3 at frame 1 to x = 3 at frame 48.", floor_and("uv_sphere", "Ball", size=1, location=[-3, 0, 0.5]), slide),
    "picture": ("Light the scene, point the camera at the Monkey and render a 320 by 240 picture to renders/view.png with the eevee or cycles engine and 8 samples.",
                floor_and("monkey", "Monkey", size=2, location=[0, 0, 1]), picture),
    "orbit": ("Make a turntable: the camera circles around the Statue once in 48 frames.", floor_and("cone", "Statue", size=2, location=[0, 0, 1]), orbit),
    "falls": ("Use physics so the Crate falls and lands on the Floor.", floor_and("cube", "Crate", size=1, location=[0, 0, 4]), falls),
    "lettering": ("Write the word HELLO as solid 3D letters.", None, lettering),
    "hole": ("Cut a round hole through the Wall.", lambda s: s.must("add_primitive", kind="cube", name="Wall", size=1, scale=[4, 0.3, 3], location=[0, 0, 1.5]) and s.must("transform", name="Wall", apply=True), hole),
    "sea": ("Make a sea surface with moving waves.", None, sea),
    "game-file": ("Export the Crate for my web game as models/crate.glb.", floor_and("cube", "Crate", size=1, location=[0, 0, 0.5]), game_file),
    # Written after the first twelve had been used to find weak spots, and first
    # run when the tools were finished: these measure without that head start.
    "gold": ("Make the Ring look like polished gold.", floor_and("torus", "Ring", size=2, location=[0, 0, 0.5]), gold),
    "spin": ("Spin the Gear one full turn around its vertical axis, from frame 1 to frame 49.", floor_and("cube", "Gear", size=1, location=[0, 0, 0.5]), spin),
    "lamp": ("Hang a warm point light 3 meters above the Statue.", floor_and("cone", "Statue", size=2, location=[0, 0, 1]), lamp),
    "drape": ("Make the Sheet fall like fabric and drape over the Ball.", sheet, drape),
    "round-edges": ("Give the Crate slightly rounded edges.", floor_and("cube", "Crate", size=1, location=[0, 0, 0.5]), rounded),
    "light-mesh": ("The Rock is too heavy for my phone game. Reduce it to at most 500 triangles, for good.",
                   floor_and("uv_sphere", "Rock", size=2, segments=64, location=[0, 0, 1]), light_mesh),
    "remove": ("Get rid of the Vase but keep everything else.", room, removed),
    "sprites": ("Turn the Crate into a game sprite seen from 8 directions, saved as sprites/crate.png.", floor_and("cube", "Crate", size=1, location=[0, 0, 0.5]), sprites),
}


# A correct answer for each job, by hand. --selftest runs these and also an
# empty answer, so a check that passes everything or nothing is caught.
ANSWERS = {
    "red-box": [("add_primitive", {"kind": "cube", "name": "Box", "size": 2, "location": [0, 0, 1]}), ("set_material", {"name": "Box", "base_color": [0.8, 0, 0, 1]})],
    "stack": [("add_primitive", {"kind": "uv_sphere", "name": "Ball", "size": 1, "location": [0, 0, 2.5]})],
    "put-on-table": [("transform", {"name": "Vase", "location": [0, 0, 1.05]})],
    "fence": [("add_primitive", {"kind": "cube", "name": f"Post{i}", "size": 1, "scale": [0.1, 0.1, 1], "location": [i, 0, 0.5]}) for i in range(5)],
    "slide": [("keyframe", {"name": "Ball", "frame": 1, "location": [-3, 0, 0.5]}), ("keyframe", {"name": "Ball", "frame": 48, "location": [3, 0, 0.5]})],
    "picture": [("add_light", {"kind": "sun", "name": "Sun", "energy": 3}), ("set_camera", {"location": [0, -6, 2], "target": [0, 0, 1]}),
                ("render", {"output": "renders/view.png", "engine": "cycles", "samples": 8, "width": 320, "height": 240})],
    "orbit": [("set_camera", {"location": [0, -6, 2], "target": [0, 0, 1]}), ("turntable", {"target": "Statue", "frames": 48})],
    "falls": [("rigid_body", {"objects": ["Crate"], "type": "active"}), ("rigid_body", {"objects": ["Floor"], "type": "passive"})],
    "lettering": [("text_new", {"name": "Title", "text": "HELLO", "extrude": 0.1})],
    "hole": [("add_primitive", {"kind": "cylinder", "name": "Drill", "size": 1, "rotation_deg": [90, 0, 0], "location": [0, 0, 1.5]}),
             ("boolean", {"object": "Wall", "cutter": "Drill", "operation": "difference"})],
    "sea": [("ocean", {"object": "Sea"})],
    "game-file": [("export_model", {"output": "models/crate.glb", "objects": ["Crate"]})],
    "gold": [("set_material", {"name": "Ring", "base_color": [1, 0.7, 0.3, 1], "metallic": 1, "roughness": 0.2})],
    "spin": [("keyframe", {"name": "Gear", "frame": f, "rotation_deg": [0, 0, a]}) for f, a in ((1, 0), (49, 360))],
    "lamp": [("add_light", {"kind": "point", "name": "Lamp", "energy": 200, "color": [1, 0.8, 0.5], "location": [0, 0, 5]})],
    "drape": [("cloth", {"object": "Sheet", "preset": "cotton"}), ("collision", {"objects": ["Ball"]})],
    "round-edges": [("add_modifier", {"name": "Crate", "kind": "bevel", "width": 0.05})],
    "light-mesh": [("add_modifier", {"name": "Rock", "kind": "decimate", "ratio": 0.1, "apply": True})],
    "remove": [("delete_object", {"name": "Vase"})],
    "sprites": [("render_sprites", {"output": "sprites/crate.png", "objects": ["Crate"], "directions": 8, "frame_size": 64, "engine": "cycles", "samples": 1})],
}


# Another right way to do a job. A check must not insist on the first.
ALSO = {
    "lettering": [("text_new", {"name": "Title", "text": "HELLO", "extrude": 0.1}), ("convert", {"object": "Title", "to": "mesh"})],
}


def selftest():
    opt.mode = "compact"
    for name, (prompt, setup, verify) in TASKS.items():
        for steps, want in ((ANSWERS[name], True), (ALSO.get(name), True), ([], False)):
            if steps is None:
                continue
            s = Server()
            try:
                s.must("reset_scene")
                if setup:
                    setup(s)
                for tool, args in steps:  # the way a compact client does it: search, then run by name
                    s.call("find_tools", {"task": prompt})
                    ok, text = s.call("run_tool", {"tool": tool, "args": args})
                    assert ok, f"{name} {tool}: {text}"
                try:
                    got = bool(verify(s))
                except (AssertionError, StopIteration, KeyError, IndexError):
                    if want:
                        raise
                    got = False
                assert got == want, f"{name}: the check says {got} for {'a correct' if want else 'an empty'} answer"
            finally:
                s.close()
        print("ok ", name, flush=True)
    print("BENCH SELFTEST PASS")


def chat(messages, tools):
    body = {"model": opt.model, "messages": messages, "tools": tools, "temperature": 0, "seed": 1, "max_tokens": 2000}
    if not opt.think:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    head = {"Content-Type": "application/json"}
    if os.environ.get("BENCH_API_KEY"):
        head["Authorization"] = "Bearer " + os.environ["BENCH_API_KEY"]
        body.pop("chat_template_kwargs", None)
        body.pop("seed")
    req = urllib.request.Request(opt.url.rstrip("/") + "/chat/completions", json.dumps(body).encode(), head)
    with urllib.request.urlopen(req, timeout=900) as r:
        return json.load(r)


def run(name):
    ask, setup, verify = TASKS[name]
    s = Server()
    try:
        s.must("reset_scene")
        extra = ["advanced", "modeling", "animation", "vfx"]  # for the setup and the measuring, not for the model
        if setup:
            if opt.mode == "default":
                s.must("toolsets", enable=extra)
            setup(s)
            if opt.mode == "default":
                s.must("toolsets", disable=extra)
        messages = [{"role": "system", "content": s.instructions + " Finish the whole job with tool calls, then answer in one sentence."},
                    {"role": "user", "content": ask}]
        calls = errors = read = wrote = 0
        first = None
        t0 = time.time()
        end = "turns"
        for _ in range(TURNS):
            try:
                r = chat(messages, s.tools())
            except OSError as e:
                end = f"model error: {e}"
                break
            u = r.get("usage", {})
            first = first or u.get("prompt_tokens", 0)
            read, wrote = u.get("prompt_tokens", 0), wrote + u.get("completion_tokens", 0)
            m = r["choices"][0]["message"]
            messages.append({k: v for k, v in m.items() if k in ("role", "content", "tool_calls") and v is not None})
            if not m.get("tool_calls"):
                end = "answered"
                break
            for c in m["tool_calls"]:
                calls += 1
                try:
                    args = json.loads(c["function"]["arguments"] or "{}")
                    ok, text = s.call(c["function"]["name"], args)
                except json.JSONDecodeError:
                    ok, text = False, "arguments were not valid JSON"
                errors += not ok
                if opt.verbose:
                    print("   ", "ok " if ok else "ERR", c["function"]["name"], c["function"]["arguments"][:200], "->", text[:160].replace("\n", " "), flush=True)
                messages.append({"role": "tool", "tool_call_id": c.get("id", ""), "content": ("" if ok else "ERROR: ") + text[:6000]})
        if opt.mode == "default":
            s.must("toolsets", enable=extra)
        try:
            done, why = bool(verify(s)), ""
        except (AssertionError, KeyError, StopIteration, IndexError, TypeError, ValueError) as e:
            done, why = False, f"{type(e).__name__}: {e}"[:200]
        return {"task": name, "pass": done, "calls": calls, "errors": errors, "end": end, "why": why, "first_prompt_tokens": first,
                "last_prompt_tokens": read, "output_tokens": wrote, "seconds": round(time.time() - t0, 1)}
    finally:
        s.close()


if opt.selftest:
    selftest()
    raise SystemExit
names = [t for t in opt.tasks.split(",") if t] or list(TASKS)
rows = []
for name in names:
    rows.append(run(name))
    r = rows[-1]
    print(f"{'PASS' if r['pass'] else 'FAIL'} {name}: {r['calls']} calls, {r['errors']} refused, {r['seconds']} s, {r['end']} {r['why']}", flush=True)
    if opt.out:
        with open(opt.out, "w") as f:
            json.dump({"model": opt.label or opt.model, "mode": opt.mode, "passed": sum(r["pass"] for r in rows), "of": len(rows), "tasks": rows}, f, indent=1)
print(f"{opt.label or opt.model} [{opt.mode}]: {sum(r['pass'] for r in rows)}/{len(rows)}")
