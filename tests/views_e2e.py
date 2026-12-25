"""Plans, round views and pictures for two eyes through the server, measured in the picture files as one would with a ruler.

    BLENDER_PATH=... python3 tests/views_e2e.py target/debug/blender-gpu-mcp OUT_DIR

A house with a roof is drawn to scale, a wall is moved and the drawing is made again. The pictures are read here from their
bytes, not through Blender. Writes views.json with what it measured. Uses only the standard library.
"""
# proof: {exe} {ws}
import base64
import json
import math
import os
import struct
import subprocess
import sys
import time
import zlib

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
n = 0
server = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "render"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)


def rpc(method, params):
    global n
    n += 1
    server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params}) + "\n")
    server.stdin.flush()
    while True:
        m = json.loads(server.stdout.readline())
        if m.get("id") == n:
            return m


def tool(tool_name, ok=True, **args):
    t = time.perf_counter()
    r = rpc("tools/call", {"name": tool_name, "arguments": args})["result"]
    text = r["content"][0]["text"]
    if bool(r.get("isError")) == ok:
        raise SystemExit(f"{tool_name}: expected {'success' if ok else 'a refusal'}, got: {text[:1500]}")
    print(f"{'ok ' if ok else 'err'} {tool_name} {time.perf_counter() - t:.1f} s: {text.splitlines()[0][:150]}", flush=True)
    return json.JSONDecoder().raw_decode(text[text.index("{"):])[0] if ok else text


def png(name):
    """Rows of pixels, and how many of them go into a meter of paper."""
    with open(os.path.join(ws, name), "rb") as f:
        b = f.read()
    at, data, dense = 8, b"", None
    while at < len(b):
        size, kind = struct.unpack(">I4s", b[at:at + 8])
        body = b[at + 8:at + 8 + size]
        if kind == b"IHDR":
            w, h, depth, color = struct.unpack(">IIBB", body[:10])
        elif kind == b"IDAT":
            data += body
        elif kind == b"pHYs":
            dense = struct.unpack(">I", body[:4])[0]
        at += size + 12
    assert depth == 8 and color in (2, 6), (depth, color)
    c, raw, rows, last = 3 if color == 2 else 4, zlib.decompress(data), [], None
    for y in range(h):
        how, row = raw[y * (w * c + 1)], bytearray(raw[y * (w * c + 1) + 1:(y + 1) * (w * c + 1)])
        up = last or bytes(w * c)
        for i in range(w * c):
            a, u, d = row[i - c] if i >= c else 0, up[i], up[i - c] if i >= c else 0
            if how == 4:
                e = a + u - d
                e = min((abs(e - a), 0, a), (abs(e - u), 1, u), (abs(e - d), 2, d))[2]
            row[i] = (row[i] + (0, a, u, (a + u) // 2, e if how == 4 else 0)[how]) & 255
        rows.append(row)
        last = row
    return [[tuple(r[x * c:x * c + 3]) for x in range(w)] for r in rows], dense


def middle(rows, test, box=None):
    """The middle of the pixels that pass a test."""
    x0, y0, w, h = box or (0, 0, len(rows[0]), len(rows))
    got = [(x + 0.5, y + 0.5) for y in range(y0, y0 + h) for x in range(x0, x0 + w) if test(rows[y][x])]
    assert got, "nothing of that color in the picture"
    return [sum(p[k] for p in got) / len(got) for k in (0, 1)]


red = lambda p: p[0] > 90 and p[1] < 60 and p[2] < 60
green = lambda p: p[1] > 90 and p[0] < 60 and p[2] < 60
WALLS = {"West": ((-3, 0, 1.25), (0.2, 4.2, 2.5)), "East": ((3, 0, 1.25), (0.2, 4.2, 2.5)), "South": ((0, -2, 1.25), (6.2, 0.2, 2.5)), "North": ((0, 2, 1.25), (6.2, 0.2, 2.5))}


def box(name, at, size, color):
    tool("add_primitive", type="cube", name=name, size=1, location=at, scale=size)
    tool("set_material", object=name, color=color)


fact = {}
rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "views", "version": "1"}})
tool("reset_scene")
for name, (at, size) in WALLS.items():
    box(name, at, size, [0.8, 0, 0, 1] if name in ("West", "East") else [0.2, 0.2, 0.2, 1])
box("Table", (1, 0.5, 0.4), (0.8, 0.8, 0.8), [0, 0.8, 0, 1])
box("Roof", (0, 0, 2.6), (7, 5, 0.2), [0, 0, 0.8, 1])
tool("add_light", type="point", name="Lamp", location=[-1, 0, 2.2], energy=300)
before = tool("list_objects")

# 1. A floor plan at 1:50. A wall is 10 cm further off, and so it is on paper.
plan = dict(kind="plan", cut=1.2, scale=50, dpi=150, center=[0, 0, 1.3], size=[7, 5, 2.8], engine="eevee", samples=8)
got = tool("view_render", output="plan.png", record="plan.json", points=["Table"], **plan)
rows, dense = png("plan.png")
assert [len(rows[0]), len(rows)] == got["size"], got["size"]
assert abs(dense * 0.0254 - 150) < 0.1, dense


def between(rows):
    """Meters between the two red walls, by paper: pixels / pixels per meter of paper * 50."""
    line = [x for x, p in enumerate(rows[len(rows) // 2]) if red(p)]
    left, right = [x for x in line if x < len(rows[0]) // 2], [x for x in line if x >= len(rows[0]) // 2]
    return (min(right) - max(left) - 1) / dense * 50


fact["room_m"] = between(rows)
assert abs(fact["room_m"] - 5.8) < 0.02, fact
fact["table_off_px"] = math.dist(middle(rows, green), got["points"][0]["views"][0]["px"])
assert fact["table_off_px"] < 0.7, fact
tool("transform", object="East", location=[3.4, 0, 1.25])
tool("view_render", output="plan-2.png", **plan)
fact["wall_moved_m"] = between(png("plan-2.png")[0]) - fact["room_m"]
assert abs(fact["wall_moved_m"] - 0.4) < 0.02, fact
tool("transform", object="East", location=[3, 0, 1.25])

# 2. Two eyes in the room: the table is where the reply says, and its shift gives back how far away it is.
got = tool("view_render", output="pair.png", kind="stereo", at=[-2, 0.5, 0.9], look_at=[1, 0.5, 0.9], eye_distance=0.1, screen_distance=2, width=400, height=300, engine="eevee", samples=8, look="standard", points=[[0.6, 0.5, 0.9]])
p = got["points"][0]
f = got["views"][0]["lens"]["focal_pixels"]
fact["distance_from_shift_m"] = 0.1 * f / (0.1 * f / 2 - p["shift_px"])  # shift = f * d * (1 / screen - 1 / distance)
assert abs(fact["distance_from_shift_m"] - 2.6) < 0.001, (fact, p)
rows, _ = png("pair.png")
seen = [middle(rows, green, v["rect"]) for v in got["views"]]
fact["table_shift_px"] = seen[1][0] - 400 - seen[0][0]
assert abs(fact["table_shift_px"]) < abs(0.1 * f / 2) and abs(seen[0][1] - seen[1][1]) < 0.5, (fact, seen)

# 3. All around, and as a job.
job = tool("job", action="start", tool="view_render", args={"output": "round.png", "kind": "panorama", "at": [0, 0, 1.4], "width": 400, "engine": "eevee", "samples": 8, "look": "standard", "points": ["Table"]})
got = tool("job", action="wait", job=job["job"], seconds=50)
got = json.JSONDecoder().raw_decode(got["result"])[0]
fact["round_off_px"] = math.dist(middle(png("round.png")[0], green), got["points"][0]["px"])
assert got["size"] == [400, 200] and fact["round_off_px"] < 6, (fact, got)  # the middle of what is seen of a near box is not its center

# 4. What cannot be is said, and nothing changed.
assert "cycles" in tool("view_render", ok=False, output="x.png", kind="stereo_panorama", engine="eevee", at=[0, 0, 1])
assert "scale 1:" in tool("view_render", ok=False, output="x.png", kind="plan", scale=1, dpi=300)
assert "cut" in tool("view_render", ok=False, output="x.png", kind="fisheye", cut=1, at=[0, 0, 1])
tool("view_render", ok=False, output="x.png", kind="plan", from_="top")
assert not os.path.exists(os.path.join(ws, "x.png"))
with open(os.path.join(ws, "plan.json")) as f_:
    rec = json.load(f_)
assert rec["scale"] == "1:50" and rec["views"][0]["lens"]["projection"] == "orthographic", rec
r = rpc("tools/call", {"name": "view_render", "arguments": {"output": "look.png", "return_image": True, "preview_size": 120, **plan}})["result"]
seen = base64.b64decode(next(c["data"] for c in r["content"] if c["type"] == "image"))  # a model is shown a small copy
assert max(struct.unpack(">II", seen[16:24])) == 120, struct.unpack(">II", seen[16:24])
after = tool("list_objects")
assert json.dumps(before["objects"], sort_keys=True) == json.dumps(after["objects"], sort_keys=True)
server.stdin.close()
server.wait(60)
with open(os.path.join(ws, "views.json"), "w") as f_:
    json.dump(fact, f_, indent=1)
print("views e2e: OK", json.dumps(fact))
