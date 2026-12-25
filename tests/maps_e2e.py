"""A real place through the server: an elevation map, a surveyed road and stream and a scan, changed after an artist worked on it and after the map's files are gone.

    BLENDER_PATH=... python3 tests/maps_e2e.py target/debug/blender-gpu-mcp OUT_DIR

The map, the lines and the scan are written here from one formula, so every height and place is known. The hand edits and the
reading of the saved files happen in Blender alone (tests/maps_hands/hands.py). Writes maps.json with what it measured. Uses
only the standard library.
"""
# proof: {exe} {ws}
import json
import math
import os
import subprocess
import sys
import time

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "maps_hands", "hands.py")
n, server = 0, None
EAST, NORTH = 396000, 5092000  # UTM zone 32
ROAD = [[-190, -60], [-90, -40], [-20, 10], [60, 20], [130, 80], [190, 90]]
BROOK = [[-60, 190], [-40, 90], [10, 60], [30, -40], [0, -190]]
UTM = 'PROJCS["ETRS89 / UTM zone 32N",GEOGCS["ETRS89",DATUM["European_Terrestrial_Reference_System_1989",SPHEROID["GRS 1980",6378137,298.257222101]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]],PROJECTION["Transverse_Mercator"],PARAMETER["latitude_of_origin",0],PARAMETER["central_meridian",9],PARAMETER["scale_factor",0.9996],PARAMETER["false_easting",500000],PARAMETER["false_northing",0],UNIT["metre",1],AUTHORITY["EPSG","25832"]]'


def height(x, y):
    """The land, in metres above the sea, at a place counted from the middle of the map."""
    return 1540 + 12 * math.sin(x / 70) + 9 * math.cos(y / 55) + 0.05 * y


def rpc(method, params):
    global n
    n += 1
    server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params}) + "\n")
    server.stdin.flush()
    while True:
        m = json.loads(server.stdout.readline())
        if m.get("id") == n:
            return m


def start():
    global server
    server = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "editable"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "maps", "version": "1"}})


def stop():
    server.stdin.close()
    server.wait(60)


def tool(tool_name, ok=True, **args):
    t = time.perf_counter()
    r = rpc("tools/call", {"name": tool_name, "arguments": args})["result"]
    text = r["content"][0]["text"]
    if bool(r.get("isError")) == ok:
        raise SystemExit(f"{tool_name}: expected {'success' if ok else 'a refusal'}, got: {text[:1500]}")
    print(f"{'ok ' if ok else 'err'} {tool_name} {time.perf_counter() - t:.1f} s: {text.splitlines()[0][:150]}", flush=True)
    return json.loads(text[text.index("{"):]) if ok else text


def alone(what, src, dst):
    r = subprocess.run([os.environ["BLENDER_PATH"], "-b", "--factory-startup", "--python-exit-code", "1", "-P", script, "--", what, os.path.join(ws, src), os.path.join(ws, dst)], capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise SystemExit(f"{what} {src}: {(r.stdout + r.stderr)[-2500:]}")


def read(blend):
    alone("read", blend, blend + ".json")
    with open(os.path.join(ws, blend + ".json")) as f:
        return json.load(f)


def write(name, text):
    with open(os.path.join(ws, name), "w") as f:
        f.write(text)


def off(p, line):
    """How far a place lies from a line, seen from above."""
    best = 1e9
    for a, b in zip(line, line[1:]):
        d = [b[0] - a[0], b[1] - a[1]]
        t = max(0, min(1, ((p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1]) / (d[0] ** 2 + d[1] ** 2)))
        best = min(best, math.dist(p[:2], [a[0] + t * d[0], a[1] + t * d[1]]))
    return best


# The files of the place.
STEP, SIDE = 5, 120
half = STEP * SIDE / 2
write("place.asc", f"ncols {SIDE}\nnrows {SIDE}\nxllcorner {EAST - half}\nyllcorner {NORTH - half}\ncellsize {STEP}\nNODATA_value -9999\n"
      + "\n".join(" ".join(f"{height(-half + (i + 0.5) * STEP, half - (j + 0.5) * STEP):.3f}" for i in range(SIDE)) for j in range(SIDE)) + "\n")
write("place.prj", UTM)
write("lines.geojson", json.dumps({"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::25832"}}, "features": [
    {"type": "Feature", "properties": {"name": k}, "geometry": {"type": "LineString", "coordinates": [[EAST + x, NORTH + y] for x, y in v]}} for k, v in (("Mill Road", ROAD), ("Brook", BROOK))]}))
S = 25  # the scan: a piece of the land 48 m wide, 30 cm too high, counted from its own corner at (60, -120)
write("drone.ply", f"ply\nformat ascii 1.0\nelement vertex {S * S}\nproperty float x\nproperty float y\nproperty float z\nelement face {(S - 1) ** 2}\nproperty list uchar int vertex_indices\nend_header\n"
      + "".join(f"{2 * i} {2 * j} {height(60 + 2 * i, -120 + 2 * j) + 0.3 - 1500:.4f}\n" for j in range(S) for i in range(S))
      + "".join(f"4 {j * S + i} {j * S + i + 1} {j * S + S + i + 1} {j * S + S + i}\n" for j in range(S - 1) for i in range(S - 1)))

fact = {}
start()
# 1. What the map does not say is asked, and nothing is made before it is answered.
tool("reset_scene")
scan = tool("import_model", path="drone.ply")["imported"][0]
known = [{"here": [x, y], "map": [EAST + x, NORTH + y]} for x, y in ([-150, -150], [150, -120], [20, 160])]
want = {"seed": 4, "size": 400, "resolution": 257, "ground": {"map": {"file": "place.asc", "control": known, "tolerance": 0.05, "credit": "Land survey, made up for this test"}}, "light": {"elevation": 40, "direction": 200},
        "streams": [{"id": "brook", "survey": {"file": "lines.geojson", "feature": "Brook"}, "width": 3}], "routes": [{"id": "mill", "survey": {"file": "lines.geojson", "feature": "Mill Road"}, "kind": "gravel", "width": 4}],
        "scans": [{"id": "drone", "object": scan, "map": [EAST + 60, NORTH - 120], "height": 1500}], "layers": [{"id": "pines", "kind": "pine", "density": 0.004, "spacing": 5}]}
asked = tool("world_plan", world="Place", change=want)["conflicts"]
assert [c["id"] for c in asked] == ["ground.map:heights"], asked
want["ground"]["map"]["heights_from"] = "EGM2008"
tool("world_apply", world="Place", change=want)
got = tool("world_state", world="Place", places=[[12.5, -30.25]], map_places=[[EAST - 100, NORTH + 50]])
m, place, back = got["map"], *got["places"]
assert (m["crs"], m["heights_from"], m["credit"]) == ("EPSG:25832", "EGM2008", "Land survey, made up for this test"), m
fact["place_to_map_m"] = math.dist(place["map"], [EAST + 12.5, NORTH - 30.25])
fact["map_to_place_m"] = math.dist(back["here"], [-100, 50])
assert max(fact["place_to_map_m"], fact["map_to_place_m"]) < 0.001, fact
assert abs(got["scans"][0]["ground_above_scan_m"]["middle"] + 0.3) < 0.05, got["scans"]
tool("save_blend", output="1-made.blend")
tool("set_camera", location=[-150, -210, 120], target=[10, 10, 35], lens_mm=30)
tool("render", output="place.png", engine="cycles", samples=16, width=800, height=450)
stop()
made = read("1-made.blend")
fact["ground_off_map_m"] = max(abs(z + m["zero"] - height(x, y)) for x, y, z in made["ground"] if off([x, y], ROAD) > 25 and off([x, y], BROOK) > 25)
fact["road_off_line_m"] = max(off(p, ROAD) for p in made["road"]) - 2
assert fact["ground_off_map_m"] < 0.05 and made["bridge"], fact

# 2. The artist, without the assistant. Then the files of the map are gone.
alone("edit", "1-made.blend", "2-artist.blend")
before = read("2-artist.blend")
for f in ("place.asc", "place.prj", "lines.geojson", "drone.ply"):
    os.remove(os.path.join(ws, f))

# 3. A wider road: the mound and the scan stay as the artist left them.
start()
tool("open_blend", path="2-artist.blend")
tool("world_apply", world="Place", change={"routes": [{"id": "mill", "width": 5}]})
tool("save_blend", output="3-wider.blend")
kept = read("3-wider.blend")
near = [k for k, p in enumerate(before["ground"]) if math.dist(p[:2], [-120, 100]) < 25]
fact["mound_m"] = max(before["ground"][k][2] - made["ground"][k][2] for k in near)
fact["mound_changed_m"] = max(math.dist(before["ground"][k], kept["ground"][k]) for k in near)
fact["scan_changed_m"] = max(math.dist(p, q) for p, q in zip(before["scan"], kept["scan"]))
assert fact["mound_m"] > 5 and fact["mound_changed_m"] < 0.001 and fact["scan_changed_m"] < 0.001, fact
fact["wider_road_off_line_m"] = max(off(p, ROAD) for p in kept["road"]) - 2.5
assert max(fact["road_off_line_m"], fact["wider_road_off_line_m"]) < 1.8, fact  # its rounded corners and the shoulders
assert tool("world_state", world="Place")["scans"][0]["moved_by_hand"]

# 4. What cannot be done is said.
assert "place.asc" in tool("world_plan", ok=False, world="Place", change={"size": 800})
assert "ground.map" in tool("world_apply", ok=False, world="Place", change={"ground": {"map": None}})
stop()
with open(os.path.join(ws, "maps.json"), "w") as f:
    json.dump(fact, f, indent=1)
print("maps e2e: OK", json.dumps(fact))
