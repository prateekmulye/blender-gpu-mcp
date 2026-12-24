"""End-to-end for the style toolset in real Blender, over MCP.

    BLENDER_PATH=... python3 tests/style.py target/debug/blender-gpu-mcp OUT_DIR [recipe|match|motion]

recipe: edits, revisions, refusals, putting a style on and off, same picture twice, small
against large. match: a hidden recipe photographed in one scene is looked for in another,
then the run is repeated and replayed in new Blender processes. motion: held poses, read
back from the frames. The three parts share nothing, so they can run side by side.
Uses only the standard library.
"""
# proof: {exe} {ws}
import json, os, struct, subprocess, sys, zlib

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
part = sys.argv[3] if len(sys.argv) > 3 else "all"
os.makedirs(ws, exist_ok=True)
p, n = None, 0


def start():
    """A new server, so a new Blender process."""
    global p
    if p:
        p.stdin.close()
        p.wait(60)
    p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "all"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "style-test", "version": "0"}})
    rpc("notifications/initialized", notify=True)
    rpc("tools/call", {"name": "blender_status", "arguments": {}})   # the first reply after a restart tells how the last session was resumed


def rpc(method, params=None, notify=False):
    global n
    msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if not notify:
        n += 1
        msg["id"] = n
    p.stdin.write(json.dumps(msg) + "\n")
    p.stdin.flush()
    while not notify:
        m = json.loads(p.stdout.readline())
        if "id" in m:
            return m


def tool(tool_name, ok=True, says=None, **args):
    r = rpc("tools/call", {"name": tool_name, "arguments": args})["result"]
    text = r["content"][0]["text"]
    if r["isError"] == ok:
        raise SystemExit(f"{tool_name}: expected {'success' if ok else 'error'}, got: {text[:800]}")
    if says and says not in text:
        raise SystemExit(f"{tool_name}: error should mention {says!r}: {text[:400]}")
    print(f"{'ok ' if ok else 'err'} {tool_name}: {text.splitlines()[0][:150]}", flush=True)
    return json.loads(text) if ok else text


def pixels(rel):
    """The picture data of a PNG without its dates, so equal means every pixel is equal."""
    b, pos, data, head = open(os.path.join(ws, rel), "rb").read(), 8, b"", b""
    while pos < len(b):
        size, kind = struct.unpack(">I4s", b[pos:pos + 8])
        body = b[pos + 8:pos + 8 + size]
        head += body if kind == b"IHDR" else b""
        data += body if kind == b"IDAT" else b""
        pos += 12 + size
    return head, zlib.decompress(data)


def photo(rel, w=360, h=240):
    tool("render", output=rel, width=w, height=h, samples=8, engine="cycles", device="cpu")
    return pixels(rel)


def build(items, camera, sun):
    tool("reset_scene")
    for kind, name, color, where in items:
        tool("add_primitive", kind=kind, name=name, **where)
        tool("set_material", name=name, base_color=[*color, 1], roughness=0.5)
    tool("set_camera", location=camera[0], target=camera[1])
    tool("add_light", kind="sun", name="Sun", energy=3, rotation_deg=sun)
    photo("shape.png")   # rendering sets the scene's picture shape, which is part of a match


def toys():
    build([("plane", "Floor", (.35, .3, .25), dict(size=20)), ("monkey", "Hero", (.8, .25, .1), dict(size=2, location=[0, 0, 1.05])),
           ("cube", "Box", (.1, .3, .6), dict(size=1.2, location=[-2.1, .8, .6])), ("uv_sphere", "Ball", (.8, .8, .75), dict(size=1.3, location=[2, .4, .65]))],
          ([2.2, -6.5, 2.6], [0, 0, .9]), [50, 0, -30])


def grove():
    build([("plane", "Meadow", (.15, .35, .12), dict(size=30)), ("cone", "Hut", (.7, .5, .3), dict(size=2, location=[.6, -2, .9]))]
          + [("ico_sphere", f"Crown {i}", (.1 + .12 * i, .4, .1), dict(size=1.7, location=[i * 1.7 - 3.4, i * 7 % 3, 2.2])) for i in range(5)],
          ([-3, -10, 3], [0, 0, 1.2]), [40, 0, 40])


def recipe_part():
    start()
    info = tool("style_info")
    assert len(info["looks"]) == 9 and not info["saved"], info
    # Every setting can be looked up, with its range.
    total = sum(len(tool("style_info", section=s)["settings"]) for s in info["sections"])
    assert total == 70, total
    toys()
    plain = photo("plain.png")
    a = tool("style_recipe", name="ink-day", look="cel", words=["warm", "thick_lines"], set={"cel.steps": 3})
    assert a["revision"] == 1 and a["changed"]["cel.steps"] == 3, a
    tool("style_recipe", ok=False, says="line.wdth", name="ink-day", set={"line.wdth": 3})
    tool("style_recipe", ok=False, says="cel.steps", name="ink-day", set={"cel.steps": 99})
    tool("style_recipe", ok=False, says="glowy", name="ink-day", words=["glowy"])
    tool("style_recipe", ok=False, name="../out", look="cel")
    tool("style_recipe", ok=False, name="ink-day", references=["../../etc/passwd.png"])
    assert tool("style_info", recipe="ink-day")["id"] == a["id"], "a refused edit must not change the recipe"

    tool("style_apply", recipe="ink-day")
    one = photo("one.png")
    assert one != plain
    tool("style_apply", recipe="ink-day")
    assert photo("twice.png") == one, "applying twice must equal applying once"
    b = tool("style_recipe", name="ink-day", set={"background.top": [0.9, 0.5, 0.4]})
    assert b["revision"] == 2 and list(b["changed"]) == ["background.top"], b
    tool("style_apply", recipe="ink-day")
    assert photo("two.png") != one
    c = tool("style_recipe", name="ink-day", restore=1)
    assert c["revision"] == 3 and c["id"] == a["id"], c
    tool("style_apply", recipe="ink-day")
    assert photo("back.png") == one, "a restored revision must give the old picture back"
    tool("style_recipe", ok=False, says="revision", name="ink-day", restore=77)
    tool("style_recipe", name="other", **{"from": "ink-day"})
    assert tool("style_info", recipe="other")["id"] == a["id"]
    tool("style_apply", clear=True)
    assert photo("cleared.png") == plain, "clearing must give the plain picture back"
    tool("style_apply", ok=False, recipe="nobody")

    # A style looks the same small and large: line width follows the picture height.
    tool("style_apply", recipe="ink-day")
    photo("small.png", 360, 240)
    photo("large.png", 1080, 720)
    size = tool("style_measure", images=["small.png"], references=["large.png"])
    print("small against large:", size["closeness"])
    assert size["closeness"] >= 80, size
    self_ = tool("style_measure", images=["large.png"], references=["large.png"])
    assert self_["closeness"] == 100 and not self_["differences"], self_
    far = tool("style_measure", images=["large.png"], references=["plain.png"])
    assert far["closeness"] < 60 and far["differences"], far
    seen = tool("style_measure", images=["large.png"])
    assert seen["words"] and seen["pictures"][0]["palette"], seen
    # A recipe on disk that was edited by hand to nonsense is refused, not half applied.
    path = os.path.join(ws, "styles", "other", "recipe.json")
    text = open(path).read()
    open(path, "w").write(text.replace('"steps": 3', '"steps": "many"'))
    assert open(path).read() != text
    tool("style_apply", ok=False, recipe="other")
    open(path, "w").write(text)

    brief = tool("style_brief", recipe="ink-day", subject_text="a toy monkey on a table", width=384, height=256, samples=8)
    assert brief["prompt"].startswith("a toy monkey on a table, ") and brief["seed"] == 1 and len(brief["start_frame"]["sha256"]) == 64, brief
    again = tool("style_brief", recipe="ink-day", subject_text="a toy monkey on a table", frame=False)
    assert again["prompt"] == brief["prompt"] and "start_frame" not in again, again
    back = tool("style_measure", images=[brief["start_frame"]["path"]], references=["large.png"])
    assert back["closeness"] >= 80, back

    # A lens keeps the subject's size: the camera steps back.
    tool("style_apply", clear=True)
    tool("style_recipe", name="far", set={"camera.lens_mm": 100})
    before = [o for o in tool("list_objects")["objects"] if o["name"] == "Camera"][0]["location"]
    tool("style_apply", recipe="far", subject="Hero")
    after = [o for o in tool("list_objects")["objects"] if o["name"] == "Camera"][0]["location"]
    assert after[1] < before[1] - 5, (before, after)
    tool("style_apply", clear=True)
    assert [o for o in tool("list_objects")["objects"] if o["name"] == "Camera"][0]["location"] == before
    print("RECIPE PASS", flush=True)


HIDDEN = {"cel.steps": 2, "line.width": 7, "grade.warmth": 0.3, "light.azimuth": 60, "background.top": [0.9, 0.5, 0.4], "background.bottom": [0.98, 0.8, 0.55]}


def match_part():
    start()
    grove()
    tool("style_recipe", name="hidden", look="cel", set=HIDDEN, seed=5)
    tool("style_apply", recipe="hidden")
    photo("refs/ref.png", 480, 320)
    ask = dict(references=["refs/ref.png"], target=99, max_renders=30, device="cpu")
    toys()
    tool("style_match", ok=False, says="reference", recipe="found")
    tool("style_match", ok=False, recipe="found", references=["refs/none.png"])
    r = tool("style_match", recipe="found", **ask)
    print("match:", json.dumps({k: r[k] for k in ("before", "closeness", "start", "renders", "stopped", "parts", "falls_short")}))
    assert r["start"] == "cel", "it must recognise the kind of look in a scene it has never seen"
    assert r["closeness"] >= r["before"] + 20 and r["renders"] <= 30 and not r["reached"] and r["falls_short"], r
    steps = [json.loads(x) for x in open(os.path.join(ws, r["folder"], "steps.jsonl"))]
    assert len(steps) == r["renders"] and max(s["closeness"] for s in steps) >= r["closeness"] - 0.1
    assert tool("style_info", recipe="found")["match"]["run"] == r["run"]
    shown = photo("found.png")
    kept = tool("style_match", recipe="found", **ask)
    assert kept["reused"] and kept["run"] == r["run"], kept

    start()   # a different Blender process
    toys()
    f = tool("style_match", recipe="found2", **ask)
    other = [json.loads(x) for x in open(os.path.join(ws, f["folder"], "steps.jsonl"))]
    assert f["run"] == r["run"] and other == steps, "every step of a run must repeat, down to the pixel hash"
    assert photo("found2.png") == shown
    tool("style_apply", clear=True)
    again = tool("style_replay", recipe="found", steps=[1, 9, r["best_step"]], device="cpu")
    assert again["same_scene"] and again["identical"] == 3 and again["largest_difference"] == 0, again
    tool("transform", name="Box", location=[-1.5, 0.2, 0.6])
    moved = tool("style_replay", recipe="found", device="cpu")
    assert not moved["same_scene"] and moved["notes"] and moved["identical"] == 0, "a changed scene must be reported"
    tool("style_replay", ok=False, says="no match run", recipe="hidden")
    # Only what may change changes.
    tool("transform", name="Box", location=[-2.1, 0.8, 0.6])
    was = tool("style_info", recipe="found")["changed_from_plain"]
    tool("style_match", recipe="found", target=100, max_renders=8, adjust=["color"], device="cpu")
    now = tool("style_info", recipe="found")["changed_from_plain"]
    assert not [k for k in set(was) | set(now) if was.get(k) != now.get(k) and not k.startswith(("grade.", "tones."))], (was, now)
    print("MATCH PASS", flush=True)


def motion_part():
    start()
    tool("reset_scene")
    tool("add_primitive", kind="cube", name="Mover", size=1)
    tool("set_camera", location=[0, -9, 2], target=[0, 0, 0])
    tool("set_timeline", frame_start=1, frame_end=24)
    tool("keyframe", name="Mover", frame=1, location=[-3, 0, 0], interpolation="LINEAR")
    tool("keyframe", name="Mover", frame=24, location=[3, 0, 0], interpolation="LINEAR")
    for hold in (1, 2, 3):
        tool("style_recipe", name=f"hold{hold}", look="cel", set={"motion.hold": hold})
        tool("style_apply", recipe=f"hold{hold}")
        tool("render_animation", frames=f"h{hold}/f_", start=1, end=24, width=192, height=128, samples=4, engine="cycles", device="cpu", format="png")
        m = tool("style_measure", sequence=f"h{hold}")["motion"]
        assert m["hold"] == hold and m["frames"] == 24, m
    assert pixels("h2/f_0001.png") == pixels("h2/f_0002.png") != pixels("h2/f_0003.png")
    tool("style_apply", clear=True)
    tool("render_animation", frames="h0/f_", start=1, end=24, width=192, height=128, samples=4, engine="cycles", device="cpu", format="png")
    assert tool("style_measure", sequence="h0")["motion"]["hold"] == 1, "clearing must give smooth motion back"
    print("MOTION PASS", flush=True)


parts = {"recipe": recipe_part, "match": match_part, "motion": motion_part}
for k, f in parts.items():
    if part in ("all", k):
        f()
print("STYLE PASS")
p.stdin.close()
p.wait(60)
