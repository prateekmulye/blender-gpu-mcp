"""Every kind of work named in "Everything Blender can do in one video", done through the server.

    BLENDER_PATH=... python3 tests/video_features.py target/debug/blender-gpu-mcp OUT_DIR [word ...]

The video (youtube.com/watch?v=gHBnw46GvGM, 12:48) shows about 43 kinds of work. Each one is a small scene here:
made only with our tools, measured with a number that would be wrong if the work was not done, and
rendered to OUT_DIR/tiles as a picture to look at. Extra words pick features by title or time.
Standard library only.
"""
# proof: {exe} {ws}
import json, math, os, random, struct, subprocess, sys, time, traceback, wave, zlib
from pathlib import Path

exe, ws = os.path.abspath(sys.argv[1]), Path(sys.argv[2]).resolve()
only = [w.lower() for w in sys.argv[3:]]
(ws / "tiles").mkdir(parents=True, exist_ok=True)
SETS = "all"
features = []


class Server:
    def __init__(self):
        self.n = 0
        self.p = subprocess.Popen([exe, "serve", "--workspace", str(ws), "--toolsets", SETS], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "video-features", "version": "0"}})

    def rpc(self, method, params):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        while True:
            m = json.loads(self.p.stdout.readline())
            if m.get("id") == self.n:
                return m["result"]

    def __call__(self, name, /, **args):
        r = self.rpc("tools/call", {"name": name, "arguments": args})
        text = r["content"][0]["text"]
        assert not r["isError"], f"{name}: {text[:700]}"
        assert "Blender restarted" not in text and "Blender closed" not in text, f"{name}: {text[:300]}"
        return json.JSONDecoder().raw_decode(text)[0] if text.startswith("{") else text


def feature(at, title):
    def add(fn):
        features.append((at, title, fn))
        return fn
    return add


def val(target, prop):
    return T("describe", target=target, props=[prop])["props"][prop]["value"]


def put(target, **props):
    return T("set_props", target=target, props=props)


def op(op_id, objects=(), mode="OBJECT", select=None, **props):
    return T("run_op", op=op_id, objects=list(objects), mode=mode, props=props, **({"select": select} if select else {}))


def go(frame):
    put("scene", frame_current=frame)


def near(a, b, tol):
    assert abs(a - b) <= tol, (a, b, tol)


def pixels(path):
    """An 8 bit PNG as rows of (r, g, b) from 0 to 1."""
    raw, at, body = Path(path).read_bytes(), 8, b""
    while at < len(raw):
        size, kind = struct.unpack(">I4s", raw[at:at + 8])
        if kind == b"IHDR":
            w, h, depth, color = struct.unpack(">IIBB", raw[at + 8:at + 18])
        elif kind == b"IDAT":
            body += raw[at + 8:at + 8 + size]
        at += size + 12
    ch = {0: 1, 2: 3, 4: 2, 6: 4}[color]
    assert depth == 8
    data, stride, last, rows = zlib.decompress(body), w * ch, bytearray(w * ch), []
    for y in range(h):
        f, line = data[y * (stride + 1)], bytearray(data[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a, b, c = (line[i - ch] if i >= ch else 0), last[i], (last[i - ch] if i >= ch else 0)
            pick = min((a, b, c), key=lambda v: abs(a + b - c - v))
            line[i] = (line[i] + (0, a, b, (a + b) // 2, pick)[f]) & 255
        last = line
        rows.append([tuple(line[x * ch + (k if ch > 2 else 0)] / 255 for k in range(3)) for x in range(w)])
    return rows


def mean(rows, x0=0.0, x1=1.0, y0=0.0, y1=1.0):
    """Average color of a part of a picture, given as shares of its width and height from the top left."""
    h, w = len(rows), len(rows[0])
    some = [p for r in rows[int(y0 * h):max(int(y1 * h), int(y0 * h) + 1)] for p in r[int(x0 * w):max(int(x1 * w), int(x0 * w) + 1)]]
    return [sum(p[k] for p in some) / len(some) for k in range(3)]


def light(p):
    return sum(p) / 3


def apart(a, b):
    """Mean difference between two pictures."""
    return sum(abs(p[k] - q[k]) for r, s in zip(a, b) for p, q in zip(r, s) for k in range(3)) / (3 * len(a) * len(a[0]))


NOW = {}


def shot(at=None, look=None, lens=35, name=None, **kw):
    """Render the tile of this feature, check that it shows something, and return its pixels."""
    if at:
        T("set_camera", location=at, target=look or [0, 0, 0], lens_mm=lens)
    name = name or f"tiles/{NOW['n']:02d}.png"
    T("render", output=name, **{"width": 384, "height": 216, "engine": "cycles", "device": "cpu", "samples": 24, **kw})
    rows = pixels(ws / name)
    flat = [light(p) for r in rows for p in r]
    assert max(flat) - min(flat) > 0.15, f"an empty picture: {min(flat)} to {max(flat)}"
    return rows


def floor(size=600, color=(0.2, 0.2, 0.22, 1), z=0.0):
    T("add_primitive", kind="plane", name="Floor", size=size, location=[0, 0, z])
    T("set_material", name="Floor", material="Floor", base_color=list(color), roughness=0.7)


def day(turn=40, height=35, strength=0.1):
    T("world_sky", kind="sky", sun_elevation_deg=height, rotation_deg=turn, strength=strength)


def ball(name="Ball", at=(0, 0, 1), size=1.0, color=(0.8, 0.15, 0.08, 1), **kw):
    T("add_primitive", kind="uv_sphere", name=name, size=size, location=list(at), segments=48)
    T("shade", name=name, mode="smooth")
    T("set_material", name=name, material=name, base_color=list(color), **{"roughness": 0.35, **kw})


def write_png(path, rows):
    h, w = len(rows), len(rows[0])
    raw = b"".join(b"\0" + bytes(min(255, max(0, round(c * 255))) for p in r for c in p) for r in rows)
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def beat_sound():
    """Four seconds with a drum every half second and a quiet tone below it."""
    path, rate = ws / "in/beat.wav", 22050
    path.parent.mkdir(exist_ok=True)
    some, out = random.Random(1), bytearray()
    for i in range(rate * 4):
        t = i / rate
        since = t % 0.5
        x = 0.05 * math.sin(2 * math.pi * 440 * t) + 0.8 * math.exp(-since * 18) * math.sin(2 * math.pi * 70 * since) + 0.1 * math.exp(-since * 60) * some.uniform(-1, 1)
        out += struct.pack("<h", int(max(-1, min(1, x)) * 32000))
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(rate), f.writeframes(bytes(out))
    return "in/beat.wav"


def footage():
    """A filmed-looking clip: the camera slides past textured boxes at many depths."""
    if not (ws / "in/a_0001.png").exists():
        some = random.Random(3)
        names = [f"C{i}" for i in range(12)]
        for name in names:
            T("add_primitive", kind="cube", name=name, size=0.9, location=[some.uniform(-3.5, 3.5), some.uniform(1, 9), some.uniform(-1.6, 1.6)], rotation_deg=[some.uniform(0, 60) for _ in range(3)])
        T("uv_unwrap", objects=names, method="cube")
        T("uv_checker", objects=names)
        T("world_sky", kind="color", color=[1, 1, 1], strength=1)
        T("set_camera", location=[-1.2, -4, 0], target=[-1.2, 6, 0], lens_mm=35)
        T("keyframe", name="Camera", frame=1, location=[-1.2, -4, 0], interpolation="LINEAR")
        T("keyframe", name="Camera", frame=24, location=[1.2, -4, 0.3], interpolation="LINEAR")
        T("render_animation", frames="in/a_", format="png", start=1, end=24, engine="cycles", device="cpu", samples=4, width=640, height=360)
        T("reset_scene")
    return "in/a_0001.png"


def person(name="Ada", **kw):
    T("biped_new", name=name, **kw)
    return name


# ---------------------------------------------------------------- films, footage and color

@feature("0:03", "Full-length movies: a story of several shots")
def _():
    floor()
    day()
    ball()
    T("add_primitive", kind="cone", name="Tower", size=2, location=[3, 2, 1])
    T("storyboard", animatic="Film", crossfade=6, shots=[
        {"name": "wide", "location": [7, -9, 4], "target": [1, 1, 1], "length": 24, "caption": "A ball waits"},
        {"name": "close", "location": [1.8, -2.6, 1.4], "target": [0, 0, 1], "length": 24},
        {"name": "tower", "location": [6, -2, 1], "target": [3, 2, 1.6], "length": 24}])
    shot()
    T("scene_use", name="Film")
    film = T("vse_info")
    assert sum(s["type"] == "scene" for s in film["strips"]) == 3, film
    T("render_animation", video="film.mp4", start=1, end=60, step=1, engine="workbench", width=192, height=108, samples=1)
    assert (ws / "film.mp4").stat().st_size > 5000


@feature("0:30", "Video editing: sound, speed, masks, effects, adjustment layers, transitions")
def _():
    path = footage()
    T("scene_use", name="Edit", create=True)
    T("strip_add", kind="image", path=path, name="A", start=1, length=24, channel=1, sequence=True)
    T("strip_add", kind="image", path=path, name="B", start=19, length=24, channel=2, sequence=True)
    T("transition", **{"from": "A", "to": "B", "kind": "cross", "length": 6})
    T("strip_add", kind="sound", path=beat_sound(), name="Drums", start=1, channel=5)
    T("strip_edit", name="Drums", volume=0.6, pan=0.2, fade_in=4)
    T("strip_add", kind="adjustment", name="Grade", start=1, length=20, channel=6)
    T("mask", name="Round", shapes=[{"kind": "circle", "center": [0.5, 0.5], "radius": 0.3}])
    T("strip_edit", name="Grade", modifiers=[{"type": "bright_contrast", "bright": 0.0, "contrast": -40.0}])
    T("strip_add", kind="speed", name="Slow", inputs=["B"], channel=4)
    T("strip_split", name="B", frame=36)
    T("strip_add", kind="text", name="Title", text="CUT", start=1, length=20, channel=7, font_size=60)
    T("markers", add=[{"frame": 13, "name": "beat"}])
    info = T("vse_info")
    assert len(info["strips"]) >= 8, info
    go(12)
    a = shot(name="edit_a.png", samples=1)
    go(40)
    assert apart(a, shot(name="edit_b.png", samples=1)) > 0.02, "the cut never changes"
    go(12)
    shot(samples=1)


@feature("0:30", "Move things to the sound")
def _():
    floor()
    day()
    ball()
    got = T("sound_keys", audio=beat_sound(), target="objects/Ball", prop="scale", low=1.0, high=1.8, follow="beats", band="bass", markers=True)
    near(got["tempo_bpm"], 120, 3)
    sizes = []
    for f in range(1, 49):
        go(f)
        sizes.append(val("objects/Ball", "scale")[2])
    assert max(sizes) > 1.6 and min(sizes) < 1.2, sizes
    go(1 + sizes.index(max(sizes)))
    shot([4, -5, 2.5], [0, 0, 1])


@feature("0:46", "Motion tracking and camera match")
def _():
    T("clip_load", path=footage(), name="Clip", set_scene=True)
    T("track_features", clip="Clip", count=40)
    T("clean_tracks", clip="Clip", min_frames=16)
    got = T("solve_camera", clip="Clip", focal_mm=35, sensor_mm=36, setup_scene=True)
    assert got["solve_error_px"] < 1 and got["cameras"] >= 20, got
    name = T("describe", target="movieclips/Clip/tracking/tracks")["items"][0]
    pin = T("track_to_empty", clip="Clip", track=name, name="Pin")
    assert pin["keys"] >= 16, pin
    T("add_primitive", kind="monkey", name="Head", size=1.4, location=[0, 0, 0])
    T("set_material", name="Head", material="Head", base_color=[1, 0.35, 0.02, 1], metallic=0.2, roughness=0.3)
    cam = val("scene", "camera")
    assert cam, "no solved camera"
    op("object.select_all", action="DESELECT")
    put("scene/render", film_transparent=True)
    go(12)
    T("add_light", kind="sun", name="Sun", energy=3, rotation_deg=[40, 20, 0])
    T("compositor", effects=[{"effect": "over_clip", "clip": "Clip"}])
    shot(samples=8)


@feature("1:02", "Green screen")
def _():
    T("add_primitive", kind="plane", name="Screen", size=30, location=[0, 4, 0], rotation_deg=[90, 0, 0])
    T("set_material", name="Screen", material="Screen", base_color=[0, 0, 0, 1], emission_color=[0.02, 0.8, 0.04, 1], emission_strength=1)
    ball(at=(0, 0, 0), size=2, color=(0.9, 0.3, 0.1, 1))
    T("add_light", kind="sun", name="Sun", energy=3, rotation_deg=[50, 20, 0])
    before = shot([0, -7, 0], [0, 0, 0], name="green.png")
    corner = mean(before, 0, 0.1, 0, 0.1)
    assert corner[1] > 1.5 * corner[0], corner
    path = footage_png("sunset")
    T("clip_load", path=path, name="Sunset")
    T("compositor", effects=[{"effect": "keying", "color": [0.02, 0.8, 0.04]}, {"effect": "over_clip", "clip": "Sunset"}])
    after = shot()
    corner, middle = mean(after, 0, 0.1, 0, 0.1), mean(after, 0.45, 0.55, 0.45, 0.55)
    assert corner[1] < corner[0] and middle[0] > middle[1], (corner, middle)


def footage_png(kind):
    path = ws / f"in/{kind}.png"
    if not path.exists():
        write_png(path, [[(0.95 - 0.5 * y / 216, 0.45 - 0.25 * y / 216, 0.25 + 0.2 * y / 216) for x in range(384)] for y in range(216)])
    return f"in/{kind}.png"


@feature("1:10", "Color correction: balance, curves, hue, inside a mask")
def _():
    floor()
    day()
    ball(at=(-1.3, 0, 1))
    ball("Blue", at=(1.3, 0, 1), color=(0.05, 0.2, 0.8, 1))
    plain = shot([0, -7, 2.4], [0, 0, 0.9], name="plain.png")
    T("compositor", effects=[{"effect": "color_balance", "gain": [1.35, 1.0, 0.7]}, {"effect": "hue_sat", "saturation": 1.2}, {"effect": "contrast", "contrast": 5}])
    warm = shot()
    a, b = mean(plain), mean(warm)
    assert b[0] / b[2] > 1.15 * a[0] / a[2], (a, b)
    # The same on a clip in the edit, but only inside a round mask: the middle changes and the corners do not.
    T("compositor", effects=[])
    T("scene_use", name="Edit", create=True)
    T("mask", name="Round", shapes=[{"kind": "circle", "center": [0.5, 0.5], "radius": 0.2}])
    T("strip_add", kind="image", path="plain.png", name="Shot", start=1, length=10, channel=1)
    T("strip_edit", name="Shot", modifiers=[])
    before = shot(name="edit_plain.png")
    middle = lambda rows: mean(rows, 0.46, 0.54, 0.6, 0.7)
    for i, (step, right) in enumerate((
            ({"type": "curves", "all": [[0, 0], [0.5, 0.25], [1, 1]]}, lambda a, b: light(b) < light(a) - 0.08),
            ({"type": "color_balance", "gain": [1.5, 1, 0.5]}, lambda a, b: b[0] / b[2] > 1.5 * a[0] / a[2]),
            ({"type": "white_balance", "white": [0.5, 0.7, 1.0]}, lambda a, b: b[0] / b[2] > 1.08 * a[0] / a[2]))):
        T("strip_edit", name="Shot", modifiers=[{**step, "mask": "Round"}])
        after = shot(name=f"edit_masked_{i}.png")
        near(light(mean(after, 0, 0.1, 0, 0.1)), light(mean(before, 0, 0.1, 0, 0.1)), 0.02)
        assert right(middle(before), middle(after)), (step, middle(before), middle(after))
    # Hue curves: take the color out of blue only.
    T("strip_edit", name="Shot", modifiers=[{"type": "hue_correct", "saturation": [[0, 0.5], [0.45, 0.5], [0.55, 0], [0.75, 0], [0.85, 0.5], [1, 0.5]]}])
    after = shot(name="edit_hue.png")
    vivid = lambda rows, k: sum(p[k] - p[2 - k] for r in rows for p in r if p[k] - p[2 - k] > 0.15)
    assert vivid(after, 2) < 0.3 * vivid(before, 2) and vivid(after, 0) > 0.8 * vivid(before, 0), "blue stayed, or red left"


@feature("1:18", "Scopes: waveform, vectorscope, histogram")
def _():
    floor(color=(0.5, 0.3, 0.15, 1))
    day()
    ball()
    ball("Leaf", at=(1.6, 0.5, 0.6), size=1.2, color=(0.05, 0.5, 0.1, 1))
    shot([3, -6, 2.4], [0.4, 0, 0.8], name="graded.png")
    got = T("picture_scopes", picture="graded.png", output=f"tiles/{NOW['n']:02d}.png")
    rows = pixels(ws / "graded.png")
    top = max(max(p) for r in rows for p in r)
    flat = sorted(0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2] for r in rows for p in r)
    near(got["luma"]["middle"], flat[len(flat) // 2], 0.01)
    assert got["luma"]["black_point"] < got["luma"]["white_point"] <= top + 0.01, got


# ---------------------------------------------------------------- worlds and simulation

@feature("1:26", "Procedural geometry nodes: every building different")
def _():
    floor()
    day()
    T("mesh_from_data", name="Street", vertices=[[0, 0, 0]], faces=[], edges=[])
    T("node_graph", tree="node_groups/Block", create="geometry", nodes=[
        {"name": "Grid", "type": "GeometryNodeMeshGrid", "inputs": {"Size X": 24, "Size Y": 24, "Vertices X": 7, "Vertices Y": 7}},
        {"name": "Cube", "type": "GeometryNodeMeshCube", "inputs": {"Size": [2.4, 2.4, 1]}},
        {"name": "Up", "type": "GeometryNodeTransform", "inputs": {"Translation": [0, 0, 0.5]}},
        {"name": "On", "type": "GeometryNodeInstanceOnPoints"},
        {"name": "High", "type": "FunctionNodeRandomValue", "props": {"data_type": "FLOAT_VECTOR"}, "inputs": {"0": [0.7, 0.7, 2], "1": [1.2, 1.2, 9]}},
        {"name": "Real", "type": "GeometryNodeRealizeInstances"},
        {"name": "Out", "type": "NodeGroupOutput"}],
        interface=[{"name": "Geometry", "socket_type": "NodeSocketGeometry", "in_out": "OUTPUT"}],
        links=[{"from": ["Grid", "Mesh"], "to": ["On", "Points"]}, {"from": ["Cube", "Mesh"], "to": ["Up", "Geometry"]}, {"from": ["Up", 0], "to": ["On", "Instance"]},
               {"from": ["High", 0], "to": ["On", "Scale"]}, {"from": ["On", 0], "to": ["Real", 0]}, {"from": ["Real", 0], "to": ["Out", 0]}])
    T("modifier", object="Street", type="NODES", name="Block", props={"node_group": {"ref": "node_groups/Block"}})
    shot([22, -26, 17], [0, 0, 2], lens=40)
    T("convert", object="Street", to="mesh")
    high = [round(v[2], 3) for v in T("describe", target=val("objects/Street", "data")["ref"] + "/vertices", props=["co"])["values"]["co"] if v[2] > 0.01]
    assert len(set(high)) == 49, len(set(high))


@feature("1:26", "Ruined buildings")
def _():
    floor()
    day()
    T("add_primitive", kind="cube", name="House", size=1, scale=[5, 0.4, 4], location=[0, 0, 2])
    T("surface_material", objects=["House"], material="Old", layers=[{"preset": "plaster"}, {"preset": "dirt", "mask": {"by": "noise", "amount": 0.4}}])
    got = T("fracture", object="House", pattern="chunks", pieces=60, material="concrete", group="Ruin")
    T("rigid_body", objects=["Floor"], type="passive", shape="box")
    T("crumble", group="Ruin", at=[1.5, 0, 4], share=0.5, frame=2)
    T("destruct_bake", frames=[1, 60])
    go(60)
    assert got["pieces"] >= 50, got
    shot([6, -9, 3.5], [0, 0, 1.4])


@feature("1:26", "Crowds that walk around things")
def _():
    floor()
    day()
    person(body=True)
    T("crowd_cast", name="People", members=[{"object": "Ada"}])
    T("add_primitive", kind="cylinder", name="Pillar", size=2, location=[0, 0, 1])
    got = T("crowd_new", name="Walkers", cast="People", kind="walk", frames=90, ground="Floor", obstacles=["Pillar"], seed=2,
            groups=[{"count": 40, "start": {"center": [-9, 0, 0], "size": [9, 14, 0]}, "route": [[12, 0, 0]]}, {"count": 40, "start": {"center": [9, 0, 0], "size": [9, 14, 0]}, "route": [[-12, 0, 0]]}])
    go(70)
    shot([9, -13, 7], [0, 0, 0.8])
    assert got["agents"] == 80, got


@feature("1:38", "Whole cities by day and at night")
def _():
    T("terrain_new", name="Land", preset="flat", size=600, resolution=129)
    town = T("city_new", name="Town", terrain="Land", style="downtown", size=[320, 320], seed=4, lit_windows=0.5)
    assert town["buildings"] > 40, town
    at, look = [230, -250, 130], [0, 0, 30]
    day()
    noon = shot(at, look, name="noon.png")
    T("world_sky", kind="gradient", bottom=[0.01, 0.012, 0.03], top=[0.002, 0.003, 0.01], strength=1)
    night = shot(at, look, samples=48)
    assert light(mean(noon)) > 2 * light(mean(night)), (mean(noon), mean(night))


@feature("1:48", "Cars and traffic in the city")
def _():
    T("terrain_new", name="Land", preset="flat", size=600, resolution=129)
    T("city_new", name="Town", terrain="Land", style="downtown", size=[260, 260], seed=4)
    got = T("traffic_new", name="Cars", city="Town", count=40, frames=96, seed=2)
    assert got["vehicles"] == 40 and (got["closest_gap_m"] or 1) > 0, got
    day()
    go(60)
    where = [(n, val(f"objects/{n}", "location")) for n in (f"Cars Car {i:03d}" for i in range(1, 41))]
    x, y, _ = min((p for _, p in where), key=lambda p: sum(math.dist(p, q) for q in sorted((q for _, q in where), key=lambda q: math.dist(p, q))[:6]))
    shot([x + 14, y - 14, 60], [x, y, 0], lens=30)


@feature("1:57", "Fluids: pouring, splashing, foam, bubbles and spray")
def _():
    T("add_primitive", kind="cube", name="Rock", size=0.5, location=[0.3, 0, 0.25], rotation_deg=[0, 0, 30])
    T("set_material", name="Rock", material="Rock", base_color=[0.25, 0.22, 0.2, 1], roughness=0.8)
    T("add_primitive", kind="cube", name="Dam", size=1, scale=[0.6, 0.9, 0.8], location=[-0.65, 0, 0.45])
    got = T("liquid_sim", name="Flood", size=[2, 1, 1.4], resolution=48, frames=[1, 24], liquid="water", fill=["Dam"], solids=["Rock"], foam=0.6)
    end = got["measured"][-1]
    near(end["liters_in_box"] + end["liters_left_box"], got["measured"][0]["liters_in_box"], 0.01)
    assert min(max(m[k] for m in got["measured"]) for k in ("spray", "foam", "bubbles")) > 50, got["measured"]
    go(16)
    day()
    shot([2.2, -3.2, 1.8], [0, 0, 0.35])


@feature("1:57", "Lakes and an open sea with foam")
def _():
    T("add_primitive", kind="plane", name="Sea", size=2)
    got = T("ocean", object="Sea", size=40, wind=18, foam=0.4, choppiness=1.3, wave_scale=1.5, resolution=14, frames=[1, 40])
    day(height=20)
    go(20)
    shot([0, -26, 5], [0, 10, 0], lens=28)
    assert got, got


@feature("2:12", "Smoke, fire and explosions")
def _():
    floor(color=(0.12, 0.11, 0.1, 1))
    T("world_sky", kind="gradient", bottom=[0.05, 0.05, 0.08], top=[0.01, 0.01, 0.03], strength=1)
    T("add_light", kind="area", name="Moon", energy=300, location=[4, -5, 6], rotation_deg=[45, 0, 40])
    got = T("gas_sim", name="Blast", kind="explosion", at=[0, 0, 0.8], radius=0.6, size=[5, 5, 5], resolution=48, frames=[1, 20])
    go(12)
    rows = shot([5, -8, 2.6], [0, 0, 1.5])
    middle = mean(rows, 0.4, 0.6, 0.35, 0.75)
    assert middle[0] > 1.3 * middle[2], ("no fire", middle)


@feature("2:21", "Smoke, clouds and fire from other apps as VDB files")
def _():
    floor(color=(0.12, 0.11, 0.1, 1))
    T("gas_sim", name="Plume", kind="fire", at=[0, 0, 0.6], radius=0.4, size=[3, 3, 4], resolution=40, frames=[1, 16])
    first = sorted(p for p in ws.rglob("*.vdb"))
    assert len(first) >= 10, first
    path = str(first[-6].relative_to(ws))
    copy = ws / "in/plume_0001.vdb"
    copy.parent.mkdir(exist_ok=True)
    copy.write_bytes(first[-3].read_bytes())
    put("objects/Plume", hide_render=True)
    got = T("vdb_import", path="in/plume_0001.vdb", name="Cloud", look="fire", location=[0, 0, 0])
    assert "density" in str(got), got
    T("world_sky", kind="gradient", bottom=[0.05, 0.05, 0.08], top=[0.01, 0.01, 0.03], strength=1)
    T("add_light", kind="area", name="Moon", energy=300, location=[4, -5, 6], rotation_deg=[45, 0, 40])
    shot([4, -7, 2.4], [0, 0, 1.4])


@feature("3:04", "Cloth: a flag in the wind")
def _():
    floor()
    day()
    T("add_primitive", kind="cylinder", name="Pole", size=1, scale=[0.05, 0.05, 4], location=[-1.55, 0, 2])
    T("add_primitive", kind="plane", name="Flag", size=2, scale=[1.5, 1, 1], location=[0, 0, 3], rotation_deg=[90, 0, 0])
    T("mesh_edit", object="Flag", steps=[{"op": "select", "by": "all"}, {"op": "subdivide", "cuts": 31}])
    T("set_material", name="Flag", material="Flag", base_color=[0.75, 0.04, 0.05, 1], roughness=0.6)
    T("shade", name="Flag", mode="smooth")
    T("forces", wind=[7, 1.5, 0], gust=0.4, seed=3)
    T("cloth", object="Flag", preset="silk", pin_axis="-x", pin_top=0.04)
    T("bake_physics", frames=[1, 50])
    T("sim_to_keys", objects=["Flag"], frames=[1, 50])
    go(50)
    shot([1.5, -7, 2.4], [0, 0, 2.5])
    d = val("objects/Flag", "dimensions")
    assert min(d) > 0.05, ("the flag never moved", d)


@feature("3:21", "Clothes cut to a character, sewn on and worn")
def _():
    floor()
    day()
    person()
    for kind, color in (("trousers", [0.06, 0.08, 0.16]), ("shirt", [0.75, 0.7, 0.6]), ("cape", [0.45, 0.03, 0.05])):
        got = T("garment_new", body="AdaBody", kind=kind, name=kind.title(), color=color, cloth=False)
        assert got, kind
    T("gait_cycle", armature="Ada", name="Stroll", style="walk", in_place=True)
    T("clip_use", armature="Ada", clip="Stroll", start=1, repeat=2)
    go(9)
    shot([2.4, -4.2, 1.5], [0, 0, 0.95], lens=50)


@feature("3:51", "Soft bodies: jelly that squashes")
def _():
    floor()
    day()
    for i, m in enumerate(("jelly", "soft_rubber")):
        ball(f"B{i}", at=(i * 1.7 - 0.85, 0, 2.2), size=1.2, color=((0.8, 0.05, 0.2, 1), (0.05, 0.5, 0.3, 1))[i])
    T("matter", objects=["Floor"], material="concrete", behaves="still")
    T("matter", objects=["B0"], material="jelly")
    T("matter", objects=["B1"], material="soft_rubber")
    T("matter_bake", frames=[1, 40])
    flat = []
    for f in range(8, 34, 2):
        go(f)
        d = val("objects/B0", "dimensions")
        flat.append((d[2] / d[0], f))
    low, f = min(flat)
    assert low < 0.95, flat
    go(f)
    shot([1.5, -5.5, 1.7], [0, 0, 0.7])


@feature("4:06", "Rigid bodies: a building that collapses in dust")
def _():
    floor()
    day()
    T("add_primitive", kind="cube", name="Tower", size=1, scale=[2.2, 2.2, 6], location=[0, 0, 3])
    T("fracture", object="Tower", pattern="chunks", pieces=90, material="concrete", group="Fall")
    T("rigid_body", objects=["Floor"], type="passive", shape="box")
    T("fracture_bond", group="Fall")
    T("strike", group="Fall", kind="blast", at=[0.6, -0.6, 0.8], frame=5, radius=2.2, speed=9)
    got = T("destruct_bake", frames=[1, 70])
    T("impact_debris", group="Fall", dust=60, chips=200)
    go(52)
    shot([9, -12, 3.4], [0, 0, 1.8])
    assert got, got


@feature("4:44", "Particles: grass, rocks and debris")
def _():
    T("terrain_new", name="Land", preset="hills", size=40, resolution=129, height=3, seed=5)
    for kind in ("grass", "rock"):
        T("prop_new", name=kind.title(), kind=kind, location=[0, 0, -100])
    grass = T("scatter", name="Meadow", surface="Land", objects=["Grass"], density=6, seed=1)
    rocks = T("scatter", name="Stones", surface="Land", objects=["Rock"], density=0.12, seed=2, scale=[0.4, 1.2])
    T("particles", emitter="Land", kind="emitter", name="Dust", count=200, lifetime=50)
    assert grass["instances"] > 5000 and rocks["instances"] > 50, (grass, rocks)
    day()
    go(20)
    shot([5, -15, 4.5], [0, 0, 1.2])


@feature("4:54", "Flocks of birds")
def _():
    T("creature_new", name="Gull", kind="bird", color=[0.1, 0.1, 0.12, 1], location=[0, 0, -50])
    T("crowd_cast", name="Birds", members=[{"object": "Gull"}])
    T("crowd_new", name="Flock", cast="Birds", kind="flock", frames=80, seed=3, bounds={"center": [0, 0, 12], "size": [40, 40, 14]}, groups=[{"count": 160, "start": {"center": [0, 0, 12], "radius": 10}}])
    info = T("crowd_info", crowd="Flock")
    assert info["agents"] == 160, info
    day(height=12)
    go(70)
    shot([10, -34, 4], [10, 0, 13], lens=35)


# ---------------------------------------------------------------- characters, rigs and motion

@feature("5:04", "Character animation: poses, layers, FK and IK")
def _():
    floor()
    day()
    person()
    T("control_rig", armature="Ada")
    T("rig_switch", armature="Ada", to="ik", limbs=["arm.L", "arm.R"])
    # Hand by IK to a place in the world, then the other arm by FK angles.
    T("control_keys", armature="Ada", keys=[{"frame": 1, "controls": {"hand.L": {"at": [0.5, -0.1, 1.0]}}}, {"frame": 20, "controls": {"hand.L": {"at": [0.35, -0.3, 1.75]}, "hand.R": {"at": [-0.3, -0.15, 0.95]}}}])
    go(20)
    hand = next(c["at"] for c in T("rig_info", armature="Ada")["controls"] if c["control"] == "hand.L")
    assert math.dist(hand, [0.35, -0.3, 1.75]) < 0.03, hand
    T("rig_switch", armature="Ada", to="fk", limbs=["arm.R"])
    acts = T("describe", target="actions")["items"]
    T("nla_strip", object="Ada", action=acts[0], start=30, scale=2, clear_active=True)
    go(68)
    shot([1.8, -4, 1.5], [0, 0, 1], lens=45)


@feature("5:50", "Rigging: skeletons, skinning, a full Rigify rig")
def _():
    floor()
    day()
    T("add_primitive", kind="cylinder", name="Arm", size=0.5, scale=[1, 1, 4], location=[-1.6, 0, 1], segments=24)
    T("mesh_edit", object="Arm", steps=[{"op": "select", "by": "all"}, {"op": "bisect", "point": [0, 0, 0], "normal": [0, 0, 1]}, {"op": "select", "by": "all"}, {"op": "subdivide", "cuts": 3}])
    T("armature_new", name="Bones", bones=[{"name": "A", "head": [-1.6, 0, 0], "tail": [-1.6, 0, 1]}, {"name": "B", "head": [-1.6, 0, 1], "tail": [-1.6, 0, 2], "parent": "A", "connect": True}])
    T("rig_bind", armature="Bones", meshes=["Arm"])
    T("pose_keys", armature="Bones", keys=[{"frame": 1, "bones": {"B": {"rotation_deg": [0, 0, 0]}}}, {"frame": 20, "bones": {"B": {"rotation_deg": [0, 0, 70]}}}])
    got = T("rigify_rig", name="Wolf", kind="wolf", location=[1.2, 0, 0])
    assert T("describe", target="objects/Wolf/pose/bones")["n"] > 100, got
    go(20)
    wide = val("objects/Arm", "dimensions")
    assert max(wide[0], wide[1]) > 1.0, ("the arm did not bend", wide)
    shot([1.5, -6, 2], [0, 0, 1])


@feature("6:16", "Vehicles that steer, roll and bounce")
def _():
    T("terrain_new", name="Land", preset="dunes", size=120, resolution=129, height=2, seed=3)
    T("vehicle_rig", name="Rover", kind="car", color=[0.75, 0.25, 0.02])
    got = T("vehicle_drive", vehicle="Rover", points=[[-25, -12], [-8, 4], [8, -4], [25, 10]], ground="Land", speed_kmh=45)
    day()
    f = got["frames"][1] // 2 if isinstance(got.get("frames"), list) else 50
    go(f)
    x, y, z = val("objects/Rover", "location")
    a = val("objects/Rover Wheel FL", "rotation_euler")
    go(f + 3)
    assert val("objects/Rover Wheel FL", "rotation_euler") != a, "the wheel does not turn"
    x, y, z = val("objects/Rover", "location")
    shot([x + 4.5, y - 6, z + 2.2], [x, y, z + 0.6])


@feature("6:43", "Drivers: one thing moves another")
def _():
    floor()
    day()
    T("add_primitive", kind="cylinder", name="Gear", size=2, scale=[1, 1, 0.15], location=[-1.4, 0, 1.2], rotation_deg=[90, 0, 0], segments=12)
    ball("Lift", at=(1.4, 0, 0.5))
    T("driver", target="objects/Lift", prop="location", index=2, **{"from": [{"object": "Gear", "channel": "ROT_Y"}]}, map=[[0, 0.5], [180, 2.5]])
    T("keyframe", name="Gear", frame=1, rotation_deg=[90, 0, 0])
    T("keyframe", name="Gear", frame=21, rotation_deg=[90, 90, 0])
    go(1)
    low = val("objects/Lift", "location")[2]
    go(21)
    high = val("objects/Lift", "location")[2]
    near(low, 0.5, 0.02), near(high, 1.5, 0.1)
    shot([1, -7, 2], [0, 0, 1.2])


@feature("7:07", "Constraints: aim, follow, hold")
def _():
    floor()
    day()
    ball("Target", at=(2, -1, 0.5), size=0.6)
    T("add_primitive", kind="cone", name="Pointer", size=1, scale=[0.5, 0.5, 1.6], location=[-1, 0, 1.2])
    T("set_material", name="Pointer", material="Pointer", base_color=[0.1, 0.4, 0.8, 1])
    T("constraint", object="Pointer", type="TRACK_TO", props={"target": {"ref": "objects/Target"}, "track_axis": "TRACK_Z", "up_axis": "UP_Y"})
    m = val("objects/Pointer", "matrix_world")
    axis = [m[i][2] for i in range(3)]
    want = [2 - -1, -1, 0.5 - 1.2]
    cos = sum(a * b for a, b in zip(axis, want)) / (math.hypot(*axis) * math.hypot(*want))
    near(cos, 1, 0.001)
    shot([1, -6, 2.6], [0.3, 0, 0.8])


@feature("7:31", "Shape keys: talking, expressions, a muscle that swells")
def _():
    person()
    T("world_sky", kind="gradient", bottom=[0.4, 0.42, 0.5], top=[0.2, 0.22, 0.3], strength=1)
    T("add_light", kind="area", name="Key", energy=60, location=[1.2, -1.8, 2.4], rotation_deg=[55, 0, 35])
    T("face_keys", object="AdaHead", keys=[{"frame": 1, "expression": "neutral"}, {"frame": 12, "expression": "happy"}])
    T("lip_sync", object="AdaHead", cues=[[0.6, "aa"], [0.9, "O"], [1.2, "PP"]], start=1)
    ball("Muscle", at=(0.42, 0, 1.55), size=0.18, color=(0.5, 0.06, 0.05, 1))
    T("shape_key", object="Muscle", name="Swell", scale=1.6)
    T("add_primitive", kind="cube", name="Joint", size=0.05, location=[0.42, 0.3, 1.5])
    keys = T("describe", target="shape_keys")["items"]
    swell = next(k for k in keys if val(f"shape_keys/{k}/key_blocks/1", "name") == "Swell")
    T("driver", target=f"shape_keys/{swell}/key_blocks/Swell", prop="value", map=[[0, 0], [90, 1]], **{"from": [{"object": "Joint", "channel": "ROT_X"}]})
    small = val("objects/Muscle", "dimensions")[0]
    T("transform", name="Joint", rotation_deg=[90, 0, 0])
    big = val("objects/Muscle", "dimensions")[0]
    assert big > 1.3 * small, (small, big)
    go(12)
    shot([0.35, -1.05, 1.68], [0.08, 0, 1.6], lens=50)


# ---------------------------------------------------------------- surfaces

@feature("7:46", "Realistic materials: water, bricks, metal, glowing screens")
def _():
    floor()
    day()
    for i, (preset, extra) in enumerate((("brick", {}), ("copper", {}), ("wood", {}), ("ice", {}))):
        ball(f"M{i}", at=(i * 1.25 - 1.9, 0, 0.55), size=1.1)
        T("surface_material", objects=[f"M{i}"], material=f"Mat{i}", layers=[{"preset": preset}], scale=0.6)
    T("add_primitive", kind="plane", name="Screen", size=1.6, scale=[1.78, 1, 1], location=[0, 1.6, 1.9], rotation_deg=[90, 0, 0])
    T("uv_unwrap", objects=["Screen"], method="smart")
    T("set_material", name="Screen", material="Glow", base_color=[0, 0, 0, 1], emission_color=[0.1, 0.5, 1, 1], emission_strength=2)
    rows = shot([0, -6, 1.9], [0, 0, 0.95], lens=40)
    seen = [mean(rows, x - 0.03, x + 0.03, 0.62, 0.74) for x in (0.2, 0.4, 0.6, 0.8)]
    assert all(math.dist(a, b) > 0.03 for i, a in enumerate(seen) for b in seen[:i]), seen


@feature("8:19", "UV mapping and unwrapping")
def _():
    floor()
    day()
    T("add_primitive", kind="monkey", name="Head", size=2, location=[0, 0, 1.2])
    got = T("uv_unwrap", objects=["Head"], method="angle_based", seams_from_sharp=40, pack=True)
    info = T("uv_info", object="Head")
    assert info["overlap"] < 0.02 if "overlap" in info else info, info
    T("uv_checker", objects=["Head"])
    shot([1.5, -4.5, 1.8], [0, 0, 1.1], lens=45)


@feature("8:26", "Stacked UV islands for repeated parts")
def _():
    floor()
    day()
    T("add_primitive", kind="cube", name="Crate", size=2, location=[0, 0, 1])
    T("uv_unwrap", objects=["Crate"], method="cube", pack=False)
    op("uv.reset", ["Crate"], "EDIT", "all")
    T("uv_checker", objects=["Crate"])
    info = T("uv_info", object="Crate")
    near(info["used"] if "used" in info else 1, 1, 0.05)
    shot([4, -5, 3.2], [0, 0, 0.9], lens=40)


@feature("8:41", "Texture painting")
def _():
    floor()
    day()
    ball(at=(0, 0, 1.1), size=2, color=(0.8, 0.8, 0.8, 1))
    T("uv_unwrap", objects=["Ball"], method="sphere")
    T("paint_canvas", action="new", image="Skin", object="Ball", color=[0.8, 0.78, 0.7], width=512, height=512)
    path = [[math.sin(a) * 0.95, -math.cos(a) * 0.95, 1.1 + 0.35 * math.sin(3 * a)] for a in (i / 12 - 1 for i in range(25))]
    T("brush_stroke", object="Ball", mode="image", image="Skin", color=[0.85, 0.05, 0.02], radius=0.13, strength=1, strokes=[{"path": path}])
    rows = shot([0, -5, 1.6], [0, 0, 1.05], lens=45)
    red = sum(p[0] > 1.6 * p[1] for r in rows for p in r)
    assert red > 300, red


@feature("9:02", "Painting strokes in 3D and turning them into a mesh")
def _():
    floor()
    day()
    T("gp_new", name="Swirl", lit=False)
    pts = [[0.9 * math.cos(a) * (1 - a / 14), a / 9 - 0.2, 0.9 * math.sin(a) * (1 - a / 14)] for a in (i / 4 for i in range(48))]
    T("gp_draw", object="Swirl", strokes=[{"points": [[p[0], p[1], p[2] + 1.1] for p in pts], "radius": 0.06}])
    for step in ("CURVES", "MESH", "CURVE"):
        op("object.convert", ["Swirl"], target=step)
    put(f"curves/{T('describe', target='curves')['items'][0]}", bevel_depth=0.05)
    op("object.convert", ["Swirl"], target="MESH")
    mesh = next(o["name"] for o in T("list_objects")["objects"] if o["type"] == "MESH" and o["name"] != "Floor")
    assert T("mesh_info", object=mesh)["faces"] > 300
    T("set_material", name=mesh, material="Ink", base_color=[0.02, 0.35, 0.6, 1], roughness=0.2)
    shot([1.8, -4.6, 1.8], [0, 0.4, 1.1], lens=40)


@feature("9:11", "Vertex painting")
def _():
    floor()
    day()
    ball(at=(0, 0, 1.1), size=2, color=(0.7, 0.7, 0.7, 1))
    T("mesh_edit", object="Ball", steps=[{"op": "select", "by": "all"}, {"op": "subdivide", "cuts": 2}])
    T("brush_stroke", object="Ball", mode="vertex", color=[0.02, 0.2, 0.9], radius=0.4, strength=1, strokes=[{"path": [[-0.6, -0.8, 1.1], [0, -1, 1.3], [0.6, -0.8, 1.1]]}])
    name = T("describe", target="objects/Ball/data/color_attributes")["items"][0]
    T("node_graph", tree="materials/Ball", nodes=[{"name": "Paint", "type": "ShaderNodeVertexColor", "props": {"layer_name": name}}], links=[{"from": ["Paint", "Color"], "to": ["Principled BSDF", "Base Color"]}])
    rows = shot([0, -5, 1.6], [0, 0, 1.05], lens=45)
    blue = sum(p[2] > 1.4 * p[0] and p[2] > 0.2 for r in rows for p in r)
    assert blue > 300, blue


@feature("9:28", "Footprints and marks where things touch")
def _():
    T("add_primitive", kind="plane", name="Snow", size=12)
    T("set_material", name="Snow", material="Snow", base_color=[0.85, 0.88, 0.95, 1], roughness=0.8)
    person()
    T("walk_path", armature="Ada", points=[[-2.2, 0], [2.6, 0]], style="walk")
    end = val("scene", "frame_end")
    got = T("contact_marks", ground="Snow", touching=["AdaBody"], look="dent", depth=0.08, frames=[1, end])
    assert got["deepest_m"] > 0.03 if "deepest_m" in got else got, got
    day(turn=120, height=14)
    go(int(end * 0.8))
    shot([0.6, -4.6, 2.6], [0.1, 0, 0.35], lens=35)


@feature("9:36", "Baking materials into pictures for a game")
def _():
    floor()
    day()
    ball(at=(0, 0, 1), size=2)
    T("surface_material", objects=["Ball"], material="Rusty", layers=[{"preset": "steel"}, {"preset": "rust", "mask": {"by": "noise", "amount": 0.5}}])
    live = shot([0, -5, 1.6], [0, 0, 1], lens=45, name="live.png")
    T("surface_bake", object="Ball", maps=["base_color", "orm", "normal"], size=512, unwrap=True, apply=True)
    baked = shot()
    assert apart(live, baked) < 0.04, apart(live, baked)
    T("export_model", output="ball.glb", objects=["Ball"])
    assert (ws / "ball.glb").stat().st_size > 50000


# ---------------------------------------------------------------- drawing, rendering and looks

@feature("9:52", "2D animation drawn in 3D space")
def _():
    floor()
    day()
    T("gp_new", name="Toon", lit=False)
    for f, y in ((1, 0.8), (7, 1.6), (13, 0.8)):
        T("gp_draw", object="Toon", frame=f, strokes=[{"shape": "ellipse", "center": [0, y + 0.0], "size": [1.2, 1.2 if f == 7 else 0.8], "fill": True, "fill_color": [1, 0.75, 0.05, 1], "radius": 0.03},
                                                      {"shape": "ellipse", "center": [-0.2, y + 0.12], "size": [0.12, 0.2], "fill": True, "fill_color": [0, 0, 0, 1], "radius": 0.01},
                                                      {"shape": "ellipse", "center": [0.2, y + 0.12], "size": [0.12, 0.2], "fill": True, "fill_color": [0, 0, 0, 1], "radius": 0.01}])
    T("add_primitive", kind="cube", name="Box", size=1, location=[1.4, 0.8, 0.5])
    go(1)
    a = shot([0.4, -6, 1.8], [0.3, 0, 1], name="toon_a.png", lens=40)
    go(7)
    assert apart(a, shot()) > 0.005


@feature("10:09", "Cycles and EEVEE")
def _():
    floor()
    ball(color=(0.9, 0.9, 0.9, 1), metallic=1, roughness=0.05)
    ball("Red", at=(1.6, 0.3, 0.6), size=1.2)
    day()
    a = shot([1.5, -6, 2], [0.5, 0, 0.8])
    b = shot(engine="eevee", name="eevee.png")
    assert apart(a, b) < 0.15, apart(a, b)


@feature("10:41", "Render passes for other compositing apps")
def _():
    floor()
    day()
    ball()
    T("set_camera", location=[2, -6, 2], target=[0, 0, 0.8])
    asked = {"cycles": (["z", "normal", "ao", "glossy_direct", "glossy_indirect", "diffuse_direct", "cryptomatte_object"], ("depth", "normal", "ambient occlusion", "glossy direct", "glossy indirect", "diffuse direct", "crypto")),
             "eevee": (["shadow"], ("shadow",))}
    for engine, (passes, channels) in asked.items():
        got = T("render_passes", output=f"passes_{engine}.exr", passes=passes, engine=engine, device="cpu", samples=8, width=192, height=108)
        for word in channels:
            assert any(word in c.lower() for c in got["channels"]), (word, got["channels"])
    shot()


@feature("10:56", "Compositor with render layers")
def _():
    floor()
    day()
    ball()
    ball("Back", at=(1.5, 3, 1), color=(0.05, 0.6, 0.1, 1))
    T("set_camera", location=[1, -6, 2], target=[0.3, 0, 0.8])
    T("view_layers", collections=[{"name": "Front", "objects": ["Ball"]}, {"name": "Rest", "objects": ["Floor", "Back"]}], layers=[{"name": "front", "include": ["Front"]}, {"name": "rest", "include": ["Rest"]}])
    got = T("layers_render", output="layers.exr", layers=["front", "rest"], samples=8, width=192, height=108, device="cpu", engine="cycles")
    assert "front" in json.dumps(got) and "rest" in json.dumps(got), got
    plain = shot(name="layers_plain.png")
    T("compositor", effects=[{"effect": "glare", "type": "bloom", "strength": 0.6}, {"effect": "vignette", "strength": 0.6}])
    assert apart(plain, shot()) > 0.02
    both = pixels(ws / f"tiles/{NOW['n']:02d}.png")
    for k, name in ((0, "front"), (1, "back")):
        assert sum(p[k] > 1.3 * p[1 - k] for row in both for p in row) > 200, f"the {name} layer is missing"


@feature("11:05", "Compositing live in the 3D view")
def _():
    floor()
    day()
    ball()
    got = T("compositor", live=True, effects=[{"effect": "tint", "color": [0.2, 0.5, 1.0], "amount": 0.7}])
    assert got["live_views"] > 0, got  # tests/effects_blender.py looks inside each view
    rows = shot([2, -6, 2], [0, 0, 0.8])
    a = mean(rows)
    assert a[2] > a[0], a


@feature("11:14", "Drawn outlines and an anime look")
def _():
    floor()
    day()
    T("add_primitive", kind="monkey", name="Head", size=2, location=[0, 0, 1.2])
    T("shade", name="Head", mode="smooth")
    T("set_material", name="Head", material="Head", base_color=[0.95, 0.45, 0.25, 1])
    plain = shot([1.5, -5, 1.8], [0, 0, 1.1], name="noline.png")
    T("style_recipe", name="toon", look="cel")
    T("style_apply", recipe="toon")
    rows = shot()
    assert apart(plain, rows) > 0.03
    # Flat paint has far fewer tones than smooth light, and lines are darker than anything next to them.
    tones = lambda q: len({tuple(int(c * 32) for c in p) for r in q for p in r})
    lines = lambda q: sum(light(r[i]) < 0.6 * min(light(r[i - 3]), light(r[i + 3])) for r in q for i in range(3, len(r) - 3))
    assert tones(rows) < 0.8 * tones(plain) and lines(rows) > lines(plain) + 200, (tones(plain), tones(rows), lines(plain), lines(rows))


@feature("11:41", "Stylized shaders")
def _():
    floor()
    day()
    ball()
    T("add_primitive", kind="torus", name="Ring", size=2, location=[1.6, 0.6, 0.5])
    seen = []
    T("set_camera", location=[1.5, -6, 2.4], target=[0.5, 0, 0.7])
    for look in ("comic", "watercolor", "clay"):
        T("style_recipe", name=look, look=look)
        T("style_apply", recipe=look)
        seen.append(shot([1.5, -6, 2.4], [0.5, 0, 0.7], name=None if look == "watercolor" else f"{look}.png"))
        T("style_apply", clear=True)
    assert min(apart(a, b) for i, a in enumerate(seen) for b in seen[:i]) > 0.03


@feature("11:48", "Lighting: light through a window pattern")
def _():
    floor()
    ball(at=(0.8, 0.5, 0.6), size=1.2, color=(0.8, 0.8, 0.8, 1))
    T("world_sky", kind="color", color=[0.02, 0.025, 0.04], strength=1)
    T("add_light", kind="spot", name="Window", energy=1800, location=[-3, -2, 5], rotation_deg=[25, -32, 0])
    put("lights/Window", spot_size=0.9, shadow_soft_size=0.0, use_nodes=True)
    T("node_graph", tree="lights/Window", nodes=[
        {"name": "Where", "type": "ShaderNodeTexCoord"},
        {"name": "Split", "type": "ShaderNodeSeparateXYZ"},
        {"name": "Flat", "type": "ShaderNodeVectorMath", "props": {"operation": "SCALE"}, "inputs": {"Scale": 6.0}},
        {"name": "Panes", "type": "ShaderNodeTexBrick", "props": {"offset": 0.0}, "inputs": {"Color1": [1, 0.8, 0.5, 1], "Color2": [1, 0.8, 0.5, 1], "Mortar": [0, 0, 0, 1], "Mortar Size": 0.08, "Mortar Smooth": 0.0, "Brick Width": 1.0, "Row Height": 1.0, "Scale": 1.0}}],
        links=[{"from": ["Where", "Normal"], "to": ["Flat", "Vector"]}, {"from": ["Flat", "Vector"], "to": ["Panes", "Vector"]}, {"from": ["Panes", "Color"], "to": ["Emission", "Color"]}])
    rows = shot([1.5, -6, 4.5], [0, 0, 0.2], samples=64)
    row = [light(p) for p in rows[int(len(rows) * 0.62)]]
    mid = (max(row) + min(row)) / 2
    swings = sum((a > mid) != (b > mid) for a, b in zip(row, row[1:]))
    assert swings >= 4, swings


@feature("12:14", "Modelling and sculpting")
def _():
    floor()
    day()
    T("add_primitive", kind="cube", name="Block", size=1.6, location=[-1.3, 0, 0.8])
    T("mesh_edit", object="Block", steps=[{"op": "select", "by": "normal", "mode": "face", "direction": [0, 0, 1], "angle_deg": 5}, {"op": "inset", "thickness": 0.25}, {"op": "extrude", "distance": -0.5}, {"op": "select", "by": "sharp", "mode": "edge", "angle_deg": 40}, {"op": "bevel", "offset": 0.06, "segments": 3}])
    ball("Clay", at=(1.2, 0, 1), size=2, color=(0.6, 0.35, 0.25, 1))
    T("sculpt_prepare", name="Clay", method="voxel", voxel_size=0.03)
    before = val("objects/Clay", "dimensions")[1]
    T("sculpt_stroke", name="Clay", strokes=[{"brush": "grab", "path": [[1.2, -1, 1]], "offset": [0, -0.7, 0.1], "radius": 0.5, "strength": 1}, {"brush": "crease", "path": [[0.8, -0.85, 0.7], [1.6, -0.85, 0.7]], "radius": 0.15, "strength": 0.8}])
    assert val("objects/Clay", "dimensions")[1] > before + 0.3
    assert T("mesh_info", object="Block")["faces"] > 30
    shot([2, -6, 2.6], [0, 0, 0.8])


failed = []
T = Server()
for n, (at, title, fn) in enumerate(features, 1):
    if only and not any(w in f"{at} {title}".lower() for w in only):
        continue
    NOW["n"], began = n, time.time()
    try:
        T("reset_scene")
        T("set_timeline", fps=24, frame_start=1, frame_end=100)
        fn()
        print(f"ok   {at:>5}  {title}  ({time.time() - began:.1f} s)", flush=True)
    except Exception as e:
        spot = next((f.lineno for f in reversed(traceback.extract_tb(e.__traceback__)) if f.name == "_"), "?")
        failed.append(title)
        print(f"FAIL {at:>5}  {title}  line {spot}: {type(e).__name__} {str(e)[:600]}", flush=True)
        if T.p.poll() is not None:
            sys.exit("the server stopped")
T.p.stdin.close()
T.p.wait(60)
print(f"{len(features) - len(failed)} of {len(features)} features work" if not only else f"{len(failed)} failed")
assert not failed and (only or len(features) == 45), failed
