"""Tools no other suite runs, checked by measuring what they did.

    BLENDER_PATH=... python3 tests/measured.py target/debug/blender-gpu-mcp
Standard library only.
"""
# proof: {exe}
import json, subprocess, sys, tempfile

ws = tempfile.mkdtemp(prefix="bgmcp-measured-")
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
    assert "Blender restarted" not in text and "Blender closed" not in text, f"{name} {args}: {text[:300]}"
    return json.loads(text) if text.startswith("{") else text


def heights(name, frame):
    tool("set_props", target="scene", props={"frame_current": frame})
    m = tool("mesh_info", object=name)
    return m["bounds_min"][2], m["bounds_max"][2]


# join_objects: two boxes become one object that keeps every corner of both.
tool("reset_scene")
tool("add_primitive", kind="cube", name="A", size=1, location=[0, 0, 0.5])
tool("add_primitive", kind="cube", name="B", size=1, location=[3, 0, 0.5])
tool("join_objects", names=["A", "B"], into="Pair")
assert [o["name"] for o in tool("list_objects")["objects"]] == ["Pair"]
m = tool("mesh_info", object="Pair")
assert m["verts"] == 16 and m["bounds_min"] == [-0.5, -0.5, 0] and m["bounds_max"] == [3.5, 0.5, 1], m

# soft_body: a jelly ball falls, lands on the floor instead of passing through,
# and is flatter on landing than it was in the air.
tool("reset_scene")
tool("add_primitive", kind="plane", name="Floor", size=10)
tool("add_primitive", kind="uv_sphere", name="Jelly", size=1, location=[0, 0, 2])
tool("collision", objects=["Floor"])
tool("soft_body", object="Jelly", goal=False, stiffness=0.5, bend=2, mass=1)
tool("bake_physics", frames=[1, 40])
runs = [heights("Jelly", f) for f in range(1, 41, 3)]
print("jelly (bottom, top) by frame:", runs)
low, high = runs[0]
assert abs(low - 1.5) < 0.01 and abs(high - 2.5) < 0.01, runs[0]
assert min(b for b, _ in runs) > -0.1, "it fell through the floor"
assert min(b for b, _ in runs) < 0.2, "it never landed"
assert min(t - b for b, t in runs) < 0.9, "it never squashed"

# delete_object: joints and bodies can go after the simulation has played, and
# Blender keeps playing. (It used to crash; a chain makes that near certain.)
tool("reset_scene")
for i in range(12):
    tool("add_primitive", kind="cube", name=f"P{i}", size=0.8, location=[i, 0, 6])
tool("rigid_body", objects=["P0"], type="passive")
tool("rigid_body", objects=[f"P{i}" for i in range(1, 12)], type="active")
for i in range(11):
    tool("rigid_connect", a=f"P{i}", b=f"P{i + 1}", type="hinge", name=f"J{i}")
for f in range(1, 15):
    heights("P5", f)
for gone in ("J0", "J4", "P8", "J2", "P3"):
    tool("delete_object", name=gone)
    for f in (15, 16, 17, 18, 19, 1, 2, 3):
        heights("P5", f)
for f in range(1, 30):
    low, _ = heights("P5", f)
assert low < 3, f"with its chain cut P5 should fall, but it is at {low}"
left = {o["name"] for o in tool("list_objects")["objects"]}
assert not left & {"J0", "J4", "P8", "J2", "P3"} and "P5" in left, left

p.stdin.close()
assert p.wait(timeout=60) == 0
print("MEASURED PASS")
