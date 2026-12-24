"""scene_check against scenes whose answers are known, in real Blender.

    BLENDER_PATH=... python3 tests/scene_check.py target/debug/blender-gpu-mcp
Standard library only.
"""
# proof: {exe}
import json, subprocess, sys, tempfile

ws = tempfile.mkdtemp(prefix="bgmcp-check-")
p = subprocess.Popen([sys.argv[1], "serve", "--workspace", ws, "--toolsets", "all"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
n = 0


def tool(name, /, **args):
    global n
    n += 1
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": "tools/call", "params": {"name": name, "arguments": args}}) + "\n")
    p.stdin.flush()
    while True:
        m = json.loads(p.stdout.readline())
        if m.get("id") == n:
            break
    text = m["result"]["content"][0]["text"]
    assert not m["result"]["isError"], f"{name}: {text}"
    return json.loads(text) if text.startswith("{") else text


def check(**args):
    r = tool("scene_check", **args)
    return r, {o["name"]: o for o in r["objects"]}, " | ".join(r["warnings"])


def near(a, b, tol):
    assert abs(a - b) <= tol, (a, b)


tool("reset_scene")
r, _, w = check()
assert "no camera" in w, w

# Unlit.
tool("set_world", color=[0, 0, 0], strength=0)
tool("add_primitive", kind="plane", name="Floor", size=20)
tool("add_primitive", kind="cube", name="Box", size=2, location=[0, 0, 1])
tool("set_camera", projection="orthographic", ortho_scale=10, location=[0, -20, 1], target=[0, 0, 1])
r, o, w = check(subject="Box")
assert "nothing lights" in w and "almost black" in w, w
assert o["Box"]["where"] == "centre" and o["Box"]["in_frame"] == 1 and o["Box"]["hidden"] == 0, o["Box"]
assert o["Box"]["rests_on"] == "Floor" and o["Box"]["material"] == "none"
assert not r["cutting_into_each_other"], r
# Orthographic width 10 m and a 2 m box: exactly 20% of the picture.
left, top, right, bottom = o["Box"]["box_percent"]
near(right - left, 20, 1)
near(left, 40, 1)

# Light it: the reply must follow the light.
tool("set_world", color=[1, 1, 1], strength=0.3)
r, _, w = check(subject="Box")
dim = r["picture"]["brightness"]
assert "nothing lights" not in w and dim > 0.04, (w, dim)
tool("set_world", color=[1, 1, 1], strength=20)
r, _, w = check()
assert r["picture"]["brightness"] > dim and "pure white" in w, (r["picture"], w)
tool("set_world", color=[1, 1, 1], strength=0.5)

# Hide half of it, exactly: a wall in front that covers its left half.
tool("add_primitive", kind="cube", name="Wall", size=2, location=[-1.5, -5, 1], scale=[1.5, 1, 2])
_, o, w = check(subject="Box", picture=False)
near(o["Box"]["hidden"], 0.5, 0.05)
assert o["Box"]["hidden_by"] == ["Wall"] and "hidden behind Wall" in w, (o["Box"], w)
tool("delete_object", name="Wall")

# Float it, sink it, cut it into another.
tool("transform", name="Box", location=[0, 0, 1.75])
_, o, _ = check(picture=False)
near(o["Box"]["gap_below_m"], 0.75, 0.001)
assert o["Box"]["above"] == "Floor"
tool("transform", name="Box", location=[0, 0, 0.6])
r, _, _ = check(picture=False)
cut = r["cutting_into_each_other"][0]
assert sorted(cut["objects"]) == ["Box", "Floor"]
near(cut["depth_m"], 0.4, 0.001)
tool("transform", name="Box", location=[0, 0, 1])
tool("add_primitive", kind="uv_sphere", name="Ball", size=2, location=[1.5, 0, 1])
r, _, _ = check(picture=False)
assert ["Ball", "Box"] in [sorted(c["objects"]) for c in r["cutting_into_each_other"]], r
tool("transform", name="Ball", location=[2.2, 0, 1])
r, _, _ = check(picture=False)
assert not r["cutting_into_each_other"], r

# Cut off by the edge, then out of frame, then behind the camera.
tool("transform", name="Ball", location=[5, 0, 1])
_, o, w = check(subject="Ball", picture=False)
near(o["Ball"]["in_frame"], 0.5, 0.03)
assert "cut off" in w and o["Ball"]["where"] == "middle right", (o["Ball"], w)
tool("transform", name="Ball", location=[30, 0, 1])
_, o, w = check(subject="Ball", picture=False)
assert o["Ball"]["where"] == "outside the frame" and "outside the frame" in w, w
tool("transform", name="Ball", location=[0, -40, 1])
_, o, _ = check(picture=False)
assert o["Ball"]["where"] == "behind the camera"

# At another frame, and back again, without touching the scene.
tool("keyframe", name="Box", frame=1, location=[0, 0, 1])
tool("keyframe", name="Box", frame=20, location=[0, 0, 4])
check(frame=2, picture=False)  # any frame change snaps keyed objects to their keys, as in Blender
before = tool("list_objects")
now = tool("describe", target="scene/render", props=["resolution_x", "engine", "filepath"])
_, o, _ = check(frame=20)
near(o["Box"]["gap_below_m"], 3, 0.001)
assert tool("list_objects") == before, "the check moved something"
assert tool("describe", target="scene/render", props=["resolution_x", "engine", "filepath"]) == now, "render settings changed"

# A measurement right after a move sees the move.
tool("add_primitive", kind="cube", name="Mover", size=1, location=[8, 8, 8])
tool("transform", name="Mover", location=[0, 0, 3])
assert tool("mesh_info", object="Mover")["bounds_max"] == [0.5, 0.5, 3.5]

# Standing things on things: exact, on flat and curved tops, never by guesswork.
def refused(name, /, **args):
    try:
        tool(name, **args)
    except AssertionError as e:
        return str(e)
    raise SystemExit(f"{name} {args} should have been refused")


tool("reset_scene")
got = tool("add_primitive", kind="cube", name="Table", size=2, scale=[1, 1, 0.4], on="ground")
assert (got["bottom"], got["top"], got["size"]) == (0, 0.8, [2, 2, 0.8]), got
got = tool("add_primitive", kind="uv_sphere", name="Ball", size=1, on="Table")
assert got["location"] == [0, 0, 1.3] and got["bottom"] == 0.8, got
tool("add_primitive", kind="cone", name="Cone", size=0.5, location=[7, 7, 3], rotation_deg=[0, 0, 30])
got = tool("transform", name="Cone", on="Table")  # was not above it: goes to the middle
assert got["location"][:2] == [0, 0] and got["bottom"] == 0.8, got
got = tool("transform", name="Cone", location=[0.6, 0.6, 9], on="Table")  # above it: stays there
near(got["location"][0], 0.6, 1e-3), near(got["location"][1], 0.6, 1e-3), near(got["bottom"], 0.8, 1e-3)
tool("transform", name="Table", location=[5, 0, 0.4], rotation_deg=[0, 0, 45])
got = tool("add_primitive", kind="cube", name="Book", size=0.2, on="Table")
assert got["location"][:2] == [5, 0] and abs(got["bottom"] - 0.8) < 1e-3, got
tool("add_primitive", kind="uv_sphere", name="Hill", size=10, segments=128, location=[-20, 0, 0])
got = tool("add_primitive", kind="cube", name="Hut", size=0.1, location=[-17, 0, 0], on="Hill")
near(got["bottom"], 4, 0.02)  # the dome's height 3 m from its middle, by Pythagoras
before = tool("list_objects")
assert "not above Table" in refused("add_primitive", kind="cube", name="Far", location=[50, 0, 0], on="Table")
assert "not above Table" in refused("transform", name="Book", location=[50, 0, 0], on="Table")
assert "Nowhere" in refused("transform", name="Book", on="Nowhere")
refused("transform", name="Book", on="Book")
assert tool("list_objects") == before, "a refused placement changed the scene"

# A name that is taken is said out loud, a missing one shows what exists, and a
# plain object name works as an address.
got = tool("add_primitive", kind="cube", name="Book")
assert got["name"] == "Book.001" and "Book already existed" in got["note"], got
tool("delete_object", name="Book.001")
assert "The scene has: " in refused("transform", name="Bok") and "Book" in refused("transform", name="Bok")
tool("animate", target="Book", prop="location", keys=[[1, [0, 0, 5]], [10, [0, 0, 6]]])
assert tool("describe", target="Book", props=["name"])["props"]["name"]["value"] == "Book"

# The written guides are served by the same server.
assert "film-pipeline" in tool("guide")

p.stdin.close()
assert p.wait(timeout=60) == 0
print("SCENE CHECK PASS")
