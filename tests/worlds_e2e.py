"""End-to-end for the worlds toolset, through the MCP server.

    BLENDER_PATH=... python3 tests/worlds_e2e.py target/debug/blender-gpu-mcp OUT_DIR

Builds a small world the way a client would: terrain, landforms, a city, a road
between two points, a forest and street lamps. Then checks the numbers, the
refusals, a heightmap round trip, that the render shows the world, and that
exported tiles and trees are valid GLB files that share their meshes.
The claims about shape and accuracy are tested in tests/worlds.py.
Uses only the standard library.
"""
# proof: {exe} {ws}
import json, os, struct, subprocess, sys, zlib

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "worlds"], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, text=True)
n = 0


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


def tool(tool_name, ok=True, **args):
    r = rpc("tools/call", {"name": tool_name, "arguments": args})["result"]
    text = r["content"][0]["text"]
    if r["isError"] == ok:
        raise SystemExit(f"{tool_name}: expected {'success' if ok else 'error'}, got: {text[:800]}")
    print(f"{'ok ' if ok else 'err'} {tool_name}: {text.splitlines()[0][:160]}")
    return json.loads(text) if ok else text


def glb(path):
    """The JSON part of a GLB, after checking its header and lengths."""
    data = open(os.path.join(ws, path), "rb").read()
    magic, version, size = struct.unpack("<4sII", data[:12])
    assert (magic, version, size) == (b"glTF", 2, len(data)), path
    length, kind = struct.unpack("<I4s", data[12:20])
    assert kind == b"JSON", path
    return json.loads(data[20:20 + length])


def colours(path):
    """The average linear colour of each vertex-coloured material of a GLB."""
    data = open(os.path.join(ws, path), "rb").read()
    at = 20 + struct.unpack("<I", data[12:16])[0] + 8
    doc, out = glb(path), {}
    for prim in (q for m in doc["meshes"] for q in m["primitives"]):
        a = doc["accessors"][prim["attributes"]["COLOR_0"]]
        view = doc["bufferViews"][a["bufferView"]]
        kind, size, top = {5126: ("f", 4, 1), 5123: ("H", 2, 65535), 5121: ("B", 1, 255)}[a["componentType"]]
        parts = int(a["type"][3])
        start = at + view.get("byteOffset", 0) + a.get("byteOffset", 0)
        step = view.get("byteStride", parts * size)
        rows = [struct.unpack_from("<3" + kind, data, start + i * step) for i in range(a["count"])]
        out[doc["materials"][prim["material"]]["name"]] = [sum(r[c] for r in rows) / len(rows) / top for c in range(3)]
    return out


def png_pixels(path):
    """(width, height, rows of bytes, bytes per pixel) of a non-interlaced PNG."""
    data = open(os.path.join(ws, path), "rb").read()
    at, packed = 8, b""
    while at < len(data):
        size, kind = struct.unpack(">I4s", data[at:at + 8])
        body = data[at + 8:at + 8 + size]
        if kind == b"IHDR":
            w, h, depth, colour = struct.unpack(">IIBB", body[:10])
        elif kind == b"IDAT":
            packed += body
        at += 12 + size
    bpp = {0: 1, 2: 3, 4: 2, 6: 4}[colour] * depth // 8
    raw, stride, rows, prev = zlib.decompress(packed), w * bpp, [], bytes(w * bpp)
    for y in range(h):
        kind, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b, c = prev[i], prev[i - bpp] if i >= bpp else 0
            if kind == 4:
                e = a + b - c
                a = min((abs(e - a), 0, a), (abs(e - b), 1, b), (abs(e - c), 2, c))[2]
            line[i] = (line[i] + [0, a, b, (a + b) // 2, a][kind]) & 255
        rows.append(bytes(line))
        prev = rows[-1]
    return w, h, rows, bpp


rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "worlds", "version": "0"}})
rpc("notifications/initialized", notify=True)
listed = {t["name"] for t in rpc("tools/list")["result"]["tools"]}
worlds = {"terrain_new", "terrain_erode", "terrain_shape", "terrain_query", "terrain_heightmap", "terrain_tiles", "road_new",
          "city_new", "prop_new", "lod_make", "scatter", "scatter_to_objects", "world_report"}
assert worlds <= listed, worlds - listed

# Bad arguments are refused before anything changes.
tool("reset_scene")
tool("terrain_new", ok=False, name="T", resolution=500)
tool("terrain_new", ok=False, name="T", size=1e9)
tool("terrain_new", ok=False, name="T", heightmap="../outside.png")
tool("terrain_new", ok=False, name="T", script="import os")
tool("terrain_query", ok=False, terrain="Missing")
tool("terrain_erode", ok=False, terrain="Missing")
tool("terrain_tiles", ok=False, terrain="Missing")
tool("road_new", ok=False, name="R", terrain="Missing", points=[[0, 0], [9, 9]])
tool("city_new", ok=False, name="C", terrain="Missing")
tool("prop_new", ok=False, name="P", kind="dragon")
tool("lod_make", ok=False, object="Missing")
tool("scatter_to_objects", ok=False, layer="Missing")
tool("world_report", ok=False, extra=1)
assert not tool("list_objects")["objects"]

tool("set_camera", location=[-560, -560, 330], target=[0, 0, 40], lens_mm=32)
land = tool("terrain_new", name="Land", preset="hills", size=1200, resolution=257, seed=4)
tool("terrain_heightmap", ok=False, terrain="Land", output="land.jpg")
tool("terrain_shape", terrain="Land", features=[
    {"kind": "hill", "points": [[300, 350]], "radius": 220, "height": 120},
    {"kind": "river", "points": [[340, 330], [480, 0], [500, -590]], "width": 14, "depth": 3}])
tool("terrain_erode", terrain="Land", rain=0.3, talus_deg=40)
city = tool("city_new", name="Town", terrain="Land", style="oldtown", size=[320, 260], center=[-220, -120], block_size=80, seed=2)
assert city["buildings"] > 50 and city["gates"], city
start = min(city["gates"], key=lambda g: (g[0] - 350) ** 2 + (g[1] - 300) ** 2)
road = tool("road_new", name="Hill Road", terrain="Land", points=[start[:2], [250, 250]], route=True, max_grade=10)
assert road["max_grade_pct"] <= 10.01, road
for kind, count in (("pine", 2), ("rock", 1), ("lamp", 1)):
    for i in range(count):
        tool("prop_new", name=f"{kind} {i}", kind=kind, seed=i + 1, location=[0, 0, -500])
forest = tool("scatter", name="Forest", surface="Land", objects=["pine 0", "pine 1"], density=0.02, slope=[0, 38],
              avoid=[{"object": "Hill Road", "distance": 8}, {"object": "Town Streets", "distance": 6}, {"object": "Town Buildings", "distance": 6}],
              clump={"size": 90, "cover": 0.6}, sink=0.2, lod_pixels=3)
tool("scatter", name="Lamps", along="Town Kerbs", objects=["lamp 0"], spacing=28)
tool("scatter", ok=False, name="Too many", surface="Land", objects=["rock 0"], density=100)
tool("add_primitive", kind="monkey", name="Statue", size=6, location=[0, 0, -500])
levels = tool("lod_make", object="Statue", ratios=[0.5, 0.1])["levels"]
assert levels[0]["triangles"] > levels[1]["triangles"] > levels[2]["triangles"], levels
found = tool("terrain_query", terrain="Land", points=[[250, 250]], find=2, radius=20)
assert len(found["points"]) == 1, found

report = tool("world_report")
layers = {layer["layer"]: layer for layer in report["layers"]}
assert layers["Forest"]["instances"] == forest["instances"] > 1000, report
assert sum(layers["Forest"]["by_lod"]) <= forest["instances"]
assert report["triangles_on_screen_side"] < report["triangles_without_lod"] / 2, report

# The picture holds the world: take the forest and town away and it changes a lot.
tool("add_light", kind="sun", name="Sun", energy=4, rotation_deg=[50, 0, 30])
tool("set_world", color=[0.5, 0.65, 0.9], strength=0.8)
shot = dict(engine="cycles", samples=4, width=320, height=180)
tool("render", output="world.png", **shot)
tool("export_model", output="models/town.glb", objects=["Town Buildings", "Town Blocks", "Town Streets", "Hill Road"])
tool("delete_object", name="Forest")
tool("delete_object", name="Town Buildings")
tool("render", output="bare.png", **shot)
(w, h, a, bpp), (_, _, b, _) = png_pixels("world.png"), png_pixels("bare.png")
changed = sum(abs(a[y][x * bpp + 1] - b[y][x * bpp + 1]) > 24 for y in range(h) for x in range(w)) / (w * h)
print(f"  forest and buildings change {changed:.0%} of the picture")
assert changed > 0.05, changed

# Heightmap out and back in: the same land within the steps of 16 bits.
saved = tool("terrain_heightmap", terrain="Land", output="maps/land.png")
assert png_pixels("maps/land.png")[3] == 2, "16-bit gray"
spots = [[x, y] for x in range(-500, 501, 250) for y in range(-500, 501, 250)]
before = tool("terrain_query", terrain="Land", points=spots)["points"]
tool("terrain_new", name="Copy", size=1200, resolution=257, heightmap="maps/land.png",
     height=saved["white_is"] - saved["black_is"])
after = tool("terrain_query", terrain="Copy", points=spots)["points"]
shift = [q["at"][2] - r["at"][2] for q, r in zip(before, after)]
print(f"  heightmap round trip: heights agree within {max(shift) - min(shift):.3f} m")
assert max(shift) - min(shift) < 0.05, shift
tool("delete_object", name="Copy")

# Tiles and trees leave as GLB, and the trees share their meshes.
tiles = tool("terrain_tiles", terrain="Land", tiles=2, lods=2, collection="Tiles")
names = [f"Land x{x:02d} y{y:02d} LOD{lod}" for x in range(2) for y in range(2) for lod in range(2)]
assert tiles["names"] == names[0], tiles
tool("export_model", output="models/tiles.glb", objects=names)
doc = glb("models/tiles.glb")  # with the hidden far levels, which stay hidden in the scene
assert len(doc["meshes"]) == 8 == sum("mesh" in node for node in doc["nodes"]), len(doc["meshes"])
tool("scatter", name="Grove", surface="Land", objects=["pine 0", "pine 1"], count=200, center=[0, 0], radius=150)
grove = tool("scatter_to_objects", layer="Grove", collection="Grove Trees", lod=1)
assert grove["objects"] == 200, grove
tool("export_model", output="models/grove.glb", objects=[f"Grove {i:05d}" for i in range(200)])
doc = glb("models/grove.glb")
assert sum("mesh" in node for node in doc["nodes"]) == 200 and len(doc["meshes"]) == 2, (len(doc["nodes"]), len(doc["meshes"]))
# Shaders stay in Blender, but the plain colours travel: green leaves, brown bark, dark road.
seen = {**colours("models/grove.glb"), **colours("models/town.glb"), **colours("models/tiles.glb")}
print(" ", {k: [round(c, 3) for c in v] for k, v in seen.items()})
leaf, bark, road = seen["World Leaves"], seen["World Bark"], seen["World Road"]
assert leaf[1] > 1.5 * max(leaf[0], leaf[2]) and bark[0] > bark[1] > bark[2] and max(road) < 0.06, seen
assert max(seen["World Ground"]) < 0.9 and max(max(v) for k, v in seen.items() if k.startswith("World Facade")) < 0.9, seen

p.stdin.close()
p.wait(timeout=60)
print("WORLDS OK")
