"""End-to-end: drive `blender-gpu-mcp serve` over MCP stdio and make a model and a sprite atlas.

    BLENDER_PATH=... python3 tests/e2e.py target/debug/blender-gpu-mcp OUT_DIR [--render-smoke]
(In CI/containers BLENDER_PATH can be tests/fake-blender.sh with BPY_PYTHON set.)
Uses only the standard library.
"""
# proof: {exe} {ws}
import json, os, subprocess, sys, tempfile

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
p = subprocess.Popen([exe, "serve", "--workspace", ws], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, text=True)
n = 0
def rpc(method, params=None, notify=False):
    global n
    msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if not notify:
        n += 1; msg["id"] = n
    p.stdin.write(json.dumps(msg) + "\n"); p.stdin.flush()
    if notify:
        return None
    while True:  # skip server notifications (for example tools/list_changed)
        m = json.loads(p.stdout.readline())
        if "id" in m:
            return m
        notes.append(m["method"])

notes = []

def tool(tool_name, ok=True, **args):
    name = tool_name
    r = rpc("tools/call", {"name": name, "arguments": args})["result"]
    text = r["content"][0]["text"]
    if r["isError"] == ok:
        raise SystemExit(f"{name}: expected {'success' if ok else 'error'}, got: {text[:500]}")
    print(f"{'ok ' if ok else 'err'} {name}: {text.splitlines()[0][:120]}")
    return r

def data(r):
    """Replies are compact JSON text (structuredContent only with --structured)."""
    assert "structuredContent" not in r, "structuredContent should be off by default"
    return json.loads(r["content"][0]["text"])

init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "0"}})
assert init["result"]["protocolVersion"] == "2025-06-18", init
assert init["result"]["capabilities"]["tools"]["listChanged"] is True, init
rpc("notifications/initialized", notify=True)
names = [t["name"] for t in rpc("tools/list")["result"]["tools"]]
assert "export_model" in names and "render_sprites" in names, names
assert not any("python" in x or "exec" in x for x in names), names

assert "batch" in names and "toolsets" in names, names
listed = len(json.dumps(rpc("tools/list")["result"]))
print(f"tools/list is {listed} bytes")

st = data(tool("blender_status"))
assert st["server"]["telemetry"] is False and st["server"]["raw_python"] is False
from export_checks import check_exports
check_exports(ws, tool, data)
from atlas_checks import check_atlas_exports
check_atlas_exports(ws, tool, data)
tool("reset_scene")
if "--render-smoke" in sys.argv:
    # Run separately at the minimum supported Blender version.
    import struct
    tool("add_primitive", kind="cube", name="Box")
    tool("render", output="tiny.png", engine="cycles", device="cpu", samples=1, width=32, height=32, return_image=True)
    with open(os.path.join(ws, "tiny.png"), "rb") as f:
        tiny = f.read()
    assert tiny[:8] == b"\x89PNG\r\n\x1a\n" and tiny[-8:-4] == b"IEND"
    assert struct.unpack(">II", tiny[16:24]) == (32, 32)
    # Blender 4.2 reapplies an FFmpeg preset when switching back from PNG with audio off.
    tool("toolsets", enable=["advanced"])
    fmt, enc = "scene/render/image_settings", "scene/render/ffmpeg"
    if "media_type" in data(tool("describe", target=fmt))["values"]:
        tool("set_props", target=fmt, props={"media_type": "VIDEO"})
    tool("set_props", target=fmt, props={"file_format": "FFMPEG"})
    # Nondefault rates within Blender's soft limits expose preset resets.
    preset = dict(format="MPEG4", codec="H264", audio_codec="NONE", video_bitrate=8200, gopsize=15,
                  minrate=35, maxrate=9700, muxrate=1000200, buffersize=256, packetsize=1000,
                  constant_rate_factor="HIGH", ffmpeg_preset="BEST")
    tool("set_props", target=enc, props=preset)
    before = data(tool("describe", target=enc))["values"]
    assert all(before[k] == v for k, v in preset.items()), before
    tool("render_sprites", output="tiny-sprite.png", engine="cycles", device="cpu", frame_size=32, samples=1)
    after = data(tool("describe", target=enc))["values"]
    assert after == before, ("sprite changed the FFmpeg preset", before, after)
    assert data(tool("describe", target=fmt))["values"]["file_format"] == "FFMPEG"
    p.stdin.close()
    raise SystemExit(p.wait(timeout=60))

tool("add_primitive", kind="cube", name="Crate", size=1, location=[0, 0, 0.5])
tool("add_modifier", name="Crate", kind="bevel", width=0.06, segments=3)
tool("set_material", name="Crate", base_color=[0.75, 0.45, 0.15, 1], roughness=0.7)
tool("add_primitive", kind="ico_sphere", name="Gem", size=0.45, location=[0, 0, 1.3])
tool("set_material", name="Gem", base_color=[0.2, 0.7, 1, 1], emission_color=[0.2, 0.7, 1, 1],
     emission_strength=3, transmission=0.5, dispersion=0.3, thin_film_thickness=300)
tool("shade", name="Gem", mode="smooth")
# one round trip for three scene steps
b = tool("batch", steps=[
    {"tool": "add_light", "args": {"kind": "sun", "name": "Sun", "energy": 3}},
    {"tool": "set_world", "args": {"color": [0.08, 0.08, 0.12], "strength": 0.7}},
    {"tool": "set_camera", "args": {"location": [3.5, -3.5, 2.6], "target": [0, 0, 0.7]}},
])
assert b["content"][0]["text"].count("\n") >= 2, b
# a failing step stops the batch and the batch reports an error
bad = tool("batch", ok=False, steps=[{"tool": "transform", "args": {"name": "Nope"}}, {"tool": "reset_scene"}])
assert "reset_scene" not in bad["content"][0]["text"] or "skipped" in bad["content"][0]["text"], bad
tool("batch", ok=False, steps=[{"tool": "batch", "args": {"steps": [{"tool": "gpu_info"}]}}])
# floats come back rounded: no 0.30000001192092896 noise
lo = tool("list_objects")["content"][0]["text"]
assert "0000001" not in lo and "9999999" not in lo, lo[:400]
ts = tool("toolsets")["content"][0]["text"]
assert "core" in ts, ts
tool("toolsets", ok=False, enable=["no_such_set"])
tool("set_timeline", frame_start=1, frame_end=24, fps=12)
tool("keyframe", name="Gem", frame=1, rotation_deg=[0, 0, 0], location=[0, 0, 1.3])
tool("keyframe", name="Gem", frame=13, rotation_deg=[0, 0, 180], location=[0, 0, 1.6])
tool("keyframe", name="Gem", frame=24, rotation_deg=[0, 0, 345], location=[0, 0, 1.3])
r = tool("render", output="renders/crate.png", engine="cycles", samples=16, width=320, height=320, return_image=True, preview_size=96)
assert r["content"][1]["type"] == "image"
import base64, struct
png = base64.b64decode(r["content"][1]["data"])
w, h = struct.unpack(">II", png[16:24])
assert (w, h) == (96, 96), (w, h)
assert not os.listdir(os.path.join(ws, ".bgmcp-previews")), "preview not cleaned up"
assert data(r)["output"] == "renders/crate.png", r
tool("export_model", output="models/crate.glb", collider="convex", budget="phone")
tool("render_sprites", output="sprites/crate.png", directions=8, frame_size=64, samples=4, animation="spin", frame_start=1, frame_end=24, frame_step=6)

# objects= limits the sheet: a big floor must not show up behind the gem
def png_rgb(path):
    """Rows of (r, g, b), top row first."""
    w, h, rows = png_decode(path)
    return [[tuple(row[i * 4:i * 4 + 3]) for i in range(w)] for row in rows]

def png_alpha(path):
    w, h, rows = png_decode(path)
    return w, h, [row[3::4] for row in rows]

def png_decode(path):
    """(width, height, RGBA rows) of an 8-bit RGB or RGBA PNG, standard library only."""
    import zlib
    raw = open(path, "rb").read()
    pos, idat, w = 8, b"", 0
    while pos < len(raw):
        ln, typ = struct.unpack(">I4s", raw[pos:pos + 8]); body = raw[pos + 8:pos + 8 + ln]
        if typ == b"IHDR":
            w, h, depth, ctype = struct.unpack(">IIBB", body[:10]); assert depth == 8 and ctype in (2, 6); bpp = 4 if ctype == 6 else 3
        elif typ == b"IDAT":
            idat += body
        pos += 12 + ln
    data, stride = zlib.decompress(idat), w * bpp
    prev, out = bytearray(stride), []
    for y in range(h):
        f, row = data[y * (stride + 1)], bytearray(data[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = row[i - bpp] if i >= bpp else 0; b = prev[i]; c = prev[i - bpp] if i >= bpp else 0
            if f == 1: row[i] = (row[i] + a) & 255
            elif f == 2: row[i] = (row[i] + b) & 255
            elif f == 3: row[i] = (row[i] + (a + b) // 2) & 255
            elif f == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                row[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        prev = row
        if bpp == 3:
            row = b"".join(bytes(row[i:i + 3]) + b"\xff" for i in range(0, stride, 3))
        out.append(bytes(row))
    return w, h, out

tool("add_primitive", kind="plane", name="Floor", size=50, location=[0, 0, 0])
def sprite_edges_clear(path, fs):
    """Every frame of an atlas keeps a clear border: nothing is cut off at any angle."""
    w, h, al = png_alpha(os.path.join(ws, path))
    for fy in range(0, h, fs):
        for fx in range(0, w, fs):
            edge = [al[fy][x] for x in range(fx, fx + fs)] + [al[fy + fs - 1][x] for x in range(fx, fx + fs)] + \
                   [al[y][fx] for y in range(fy, fy + fs)] + [al[y][fx + fs - 1] for y in range(fy, fy + fs)]
            assert max(edge) < 16, ("sprite touches its frame edge", path, fx, fy, max(edge))

sprite_edges_clear("sprites/crate.png", 64)
tool("add_primitive", kind="plane", name="Floor", size=50, location=[0, 0, 0])
# every sprite frame keeps a clear border: nothing is cut off at any angle
w, h, al = png_alpha(os.path.join(ws, "sprites/crate.png"))
for fy in range(0, h, 64):
    for fx in range(0, w, 64):
        edge = [al[fy][x] for x in range(fx, fx + 64)] + [al[fy + 63][x] for x in range(fx, fx + 64)] + \
               [al[y][fx] for y in range(fy, fy + 64)] + [al[y][fx + 63] for y in range(fy, fy + 64)]
        assert max(edge) < 16, ("sprite touches its frame edge", fx, fy, max(edge))
tool("render_sprites", output="sprites/gem.png", objects=["Gem"], directions=1, frame_size=32, samples=2)
w, h, al = png_alpha(os.path.join(ws, "sprites/gem.png"))
corners = [al[0][0], al[0][w - 1], al[h - 1][0], al[h - 1][w - 1]]
assert corners == [0, 0, 0, 0], f"other objects leaked into the sprite sheet: corner alpha {corners}"
# and the floor is visible again afterwards
tool("render_sprites", output="sprites/floor.png", objects=["Floor"], directions=1, frame_size=32, samples=2)
w, h, al = png_alpha(os.path.join(ws, "sprites/floor.png"))
assert al[h // 2][w // 2] > 0, "Floor stayed hidden after the sprite render"
tool("delete_object", name="Floor")

# Translation must not leave empty cells. The last pose doubles in size, so the
# first two should cover equal areas, each about a quarter of the last.
tool("reset_scene")
tool("add_primitive", kind="cube", name="Walker")
for frame, x, size in [(1, 0, 1), (2, 10, 1), (3, 20, 2)]:
    tool("keyframe", name="Walker", frame=frame, location=[x, 0, 0], scale=[size] * 3)
tool("set_timeline", frame_start=1, frame_end=3)
tool("toolsets", enable=["advanced", "render"])
def sprite_settings():
    return data(tool("describe", target="scene/render", props=[
        "engine", "film_transparent", "use_persistent_data", "resolution_x", "resolution_y",
        "pixel_aspect_x", "pixel_aspect_y", "use_multiview", "use_motion_blur", "motion_blur_shutter"]))
# Before any camera exists, catch a cross-frame collision (1 + 1X and 11 + X).
tool("set_props", target="scene/render", props={"use_multiview": True})
tool("set_props", target="scene/render/image_settings", props={"views_format": "INDIVIDUAL"})
tool("set_props", target="scene/render/views/left", props={"file_suffix": "1X"})
tool("set_props", target="scene/render/views/right", props={"file_suffix": "X"})
def collision_state():
    fmt = data(tool("describe", target="scene/render/image_settings", props=["file_format", "color_mode"]))
    return sprite_settings(), fmt, data(tool("list_objects"))
prior = collision_state()
assert [o["name"] for o in prior[2]["objects"]] == ["Walker"]
clash = tool("render_animation", ok=False, frames="anim/conflict_#", start=1, end=11, step=10,
             engine="cycles", device="cpu", samples=1, width=32, height=32)
assert "collide" in clash["content"][0]["text"] and not os.path.exists(os.path.join(ws, "anim/conflict_11X.png"))
assert collision_state() == prior, "rejected path collision changed the scene"
tool("set_props", target="scene/render", props={"use_multiview": False})

before_settings = sprite_settings()
before_walk = data(tool("list_objects"))
tool("render_sprites", output="sprites/walk.png", objects=["Walker"], directions=1, elevation_deg=0,
     frame_start=1, frame_end=3, frame_size=32, engine="eevee", samples=1)
w, h, al = png_alpha(os.path.join(ws, "sprites/walk.png"))
assert (w, h) == (96, 32), (w, h)
areas = [sum(a > 127 for row in al for a in row[x:x + 32]) for x in (0, 32, 64)]
assert min(areas) > 0 and abs(areas[0] - areas[1]) <= 8 and areas[2] > 3 * areas[0], areas
sprite_edges_clear("sprites/walk.png", 32)
assert data(tool("list_objects")) == before_walk, "sprite render changed the frame or left a camera"
assert sprite_settings() == before_settings, "sprite render changed render settings"

# Camera tracking samples poses at frame boundaries, not across the shutter interval.
tool("render_settings", motion_blur=0.5)
blur_settings = sprite_settings()
tool("render_sprites", output="sprites/sharp.png", objects=["Walker"], frame_start=1, frame_end=3,
     frame_size=64, engine="cycles", device="cpu", samples=16, elevation_deg=0)
_, _, sharp = png_alpha(os.path.join(ws, "sprites/sharp.png"))
assert all(sharp[32][x] > 127 for x in (32, 96, 160)), "motion blur emptied a sprite cell"
sprite_edges_clear("sprites/sharp.png", 64)
assert sprite_settings() == blur_settings, "sprite render changed motion blur"

# A shot camera and non-square film pixels must not override the sprite camera.
tool("toolsets", enable=["video", "animation"])
shot_cam = data(tool("set_camera", location=[100, 100, 100], target=[100, 110, 100]))["camera"]
cuts = data(tool("markers", add=[{"name": "Cut", "frame": 1, "camera": shot_cam}]))
tool("set_props", target="scene/render", props={"pixel_aspect_y": 4, "use_multiview": True})
shot_settings = sprite_settings()
walk = dict(objects=["Walker"], frame_start=1, frame_end=3, elevation_deg=0, frame_size=32, engine="eevee", samples=1)
tool("render_sprites", output="sprites/shot.png", **walk)
assert png_alpha(os.path.join(ws, "sprites/shot.png")) == (w, h, al), "shot settings changed sprite coverage"
assert sprite_settings() == shot_settings and data(tool("markers")) == cuts
tool("add_primitive", name="Occluder", kind="cube", size=5)
tool("animate", target="objects/Occluder", prop="hide_render", keys=[[1, False], [3, False]])
blocked = tool("render_sprites", ok=False, output="sprites/leak.png", **walk)
assert "visibility" in blocked["content"][0]["text"] and not os.path.exists(os.path.join(ws, "sprites/leak.png"))
assert sprite_settings() == shot_settings and data(tool("markers")) == cuts
tool("toolsets", disable=["advanced", "video", "animation", "render"])


# ---- Grease Pencil toolset: hidden until enabled
tool("gp_new", ok=False, name="Doodle")  # not enabled yet
assert not any(x.startswith("gp_") for x in [t["name"] for t in rpc("tools/list")["result"]["tools"]])
notes.clear()
tool("toolsets", enable=["grease_pencil"])
gp_names = [t["name"] for t in rpc("tools/list")["result"]["tools"]]
assert notes == ["notifications/tools/list_changed"], notes  # sent right after the toolsets reply
for need in ["gp_new", "gp_material", "gp_layer", "gp_draw", "gp_frames", "gp_modifier", "gp_info"]:
    assert need in gp_names, need
tool("reset_scene")
tool("gp_new", name="Doodle", color=[0.02, 0.02, 0.05])
tool("gp_material", object="Doodle", material="Sun", color=[0.6, 0.3, 0], fill_color=[1, 0.8, 0.1])
tool("gp_draw", object="Doodle", frame=1, strokes=[
    {"shape": "ellipse", "center": [0, 0.2], "size": [1, 1], "material": "Sun", "radius": 0.03},
    {"shape": "rect", "center": [0, -0.9], "size": [2, 0.4]},
    {"points": [[-1, 1], [0, 1.6], [1, 1]], "radii": [0.01, 0.05, 0.01]},
    {"shape": "arc", "center": [0, 0.25], "size": [0.5, 0.4], "start_deg": 200, "end_deg": 340},
    {"shape": "polygon", "center": [1.2, 0.8], "size": [0.4, 0.4], "sides": 5}])
tool("gp_frames", object="Doodle", layer="Ink", frame=1, action="copy", to=5)
tool("gp_draw", object="Doodle", layer="Ink", frame=5, strokes=[{"shape": "ellipse", "center": [0.15, 0.35], "size": [0.1, 0.1]}])
tool("gp_layer", object="Doodle", layer="Glow", opacity=0.5, blend_mode="ADD")
tool("gp_modifier", object="Doodle", kind="smooth", factor=0.3)
info = data(tool("gp_info", object="Doodle"))
ink = next(L for L in info["layers"] if L["name"] == "Ink")
assert [f["frame"] for f in ink["frames"]] == [1, 5], ink
assert [f["strokes"] for f in ink["frames"]] == [5, 6], ink
assert info["materials"] == ["Doodle_ink", "Sun"], info
# mistakes are refused
tool("gp_draw", ok=False, object="Doodle", strokes=[{"points": [[0, 0]]}])
tool("gp_draw", ok=False, object="Doodle", strokes=[{"shape": "rect", "material": "Nope"}])
tool("gp_draw", ok=False, object="Doodle", strokes=[{"shape": "rect", "python": "x"}])
tool("gp_frames", ok=False, object="Doodle", layer="Ink", frame=99, action="delete")
tool("gp_draw", ok=False, object="Doodle", layer="NewLayer", strokes=[{"shape": "rect"}, {"shape": "rect", "material": "Nope"}])
tool("gp_modifier", ok=False, object="Doodle", kind="line_art", source="Nope")
after = data(tool("gp_info", object="Doodle"))
assert after["layers"] == info["layers"] and after["modifiers"] == info["modifiers"], "a failed call changed the drawing"
tool("add_primitive", kind="cube", name="Box", size=0.2, location=[0, 3, -1.5])
tool("gp_draw", ok=False, object="Box", strokes=[{"shape": "rect"}])
tool("delete_object", name="Box")
tool("set_camera", projection="orthographic", location=[0, -6, 0.2], target=[0, 0, 0.2], ortho_scale=4)
tool("set_world", color=[1, 1, 1], strength=1)
for eng in ("cycles", "eevee"):
    tool("render", output=f"renders/doodle_{eng}.png", engine=eng, samples=4, width=128, height=128, look="standard")
    w, h, al = png_alpha(os.path.join(ws, f"renders/doodle_{eng}.png"))
    rgb = png_rgb(os.path.join(ws, f"renders/doodle_{eng}.png"))
    r, g, b = rgb[h // 2 - 6][w // 2]   # inside the sun's fill (rows are top-down)
    assert r > 230 and 200 < g < 245 and b < 140, (eng, r, g, b)
tool("render_sprites", output="sprites/doodle.png", objects=["Doodle"], directions=1, elevation_deg=0,
     frame_size=48, frame_start=1, frame_end=5, frame_step=4, engine="eevee", samples=2, look="standard", animation="blink")
w, h, al = png_alpha(os.path.join(ws, "sprites/doodle.png"))
assert (w, h) == (96, 48) and al[0][0] == 0 and sum(map(sum, al)) > 0, (w, h)
tool("gp_new", name="Outline")
tool("add_primitive", kind="monkey", name="Suz", size=1, location=[0, 2, 0])
tool("gp_modifier", object="Outline", kind="line_art", source="Suz")
tool("toolsets", disable=["grease_pencil"])
tool("gp_info", ok=False, object="Doodle")

# ---- Sculpt toolset
tool("toolsets", enable=["sculpt"])
tool("reset_scene")
tool("add_primitive", kind="cube", name="Block", size=1)
tool("sculpt_stroke", ok=False, name="Block", strokes=[{"path": [[0, 0, 0.5]]}])  # too few vertices
tool("add_primitive", kind="uv_sphere", name="Head", size=1, location=[0, 0, 0])
def bounds(obj, out):
    m = data(tool("export_model", output=out, objects=[obj], budget="desktop"))["asset"]["stats"]
    return m["bounds_min"], m["bounds_max"], m["triangles"]
lo0, hi0, _ = bounds("Head", "models/head0.glb")
tool("sculpt_prepare", name="Head", method="voxel", voxel_size=0.03)
top = hi0[1]  # glTF +Y is Blender +Z
st = data(tool("sculpt_stroke", name="Head", symmetry=["x"], strokes=[
    {"brush": "grab", "path": [[0, 0, top]], "offset": [0, 0, 0.3], "radius": 0.4, "strength": 1},
    {"brush": "draw", "path": [[0.45, -0.8, 0.2], [0.5, -0.75, 0.35]], "radius": 0.2, "strength": 0.8},
    {"brush": "crease", "path": [[-0.3, -0.9, -0.3], [0.3, -0.9, -0.3]], "radius": 0.08},
    {"brush": "smooth", "path": [[0, -1, 0]], "radius": 0.3, "strength": 0.4},
    {"brush": "inflate", "path": [[0, 1, 0]], "radius": 0.3, "invert": True}]))
assert st["vertex_moves"] > 0 and st["dabs"] > 5, st
lo1, hi1, tris_high = bounds("Head", "models/head1.glb")
assert hi1[1] > hi0[1] + 0.15, ("grab did not raise the top", hi0, hi1)
assert abs(lo1[0] + hi1[0]) < 0.02, ("x symmetry broken", lo1, hi1)
tool("sculpt_detail", name="Head", texture="voronoi", strength=0.02, scale=0.15)
low = data(tool("sculpt_lowpoly", name="Head", into="HeadLow", triangles=800))
assert 600 <= low["triangles"] <= 900 < low["source_triangles"], low
tool("bake_normals", high="Head", low="HeadLow", output="textures/head_normal.png", size=256, cage_extrusion=0.05)
w, h, rows = png_decode(os.path.join(ws, "textures/head_normal.png"))
px = [rows[y][x * 4:x * 4 + 3] for y in range(0, h, 16) for x in range(0, w, 16)]
mean = [sum(p[i] for p in px) / len(px) for i in range(3)]
assert mean[2] > mean[0] and mean[2] > mean[1] and mean[2] > 200, ("not a tangent normal map", mean)
tool("export_model", output="models/head_low.glb", objects=["HeadLow"], budget="phone")
glb = open(os.path.join(ws, "models/head_low.glb"), "rb").read()
jlen = struct.unpack("<I", glb[12:16])[0]
gltf = json.loads(glb[20:20 + jlen])
assert any("normalTexture" in m for m in gltf.get("materials", [])), "normal map missing from the GLB"
assert all("TANGENT" in p["attributes"] for m in gltf["meshes"] for p in m["primitives"]), "tangents missing"
# mistakes are refused
tool("sculpt_stroke", ok=False, name="Head", strokes=[{"brush": "chisel", "path": [[0, 0, 0]]}])
tool("sculpt_stroke", ok=False, name="Head", strokes=[{"path": []}])
tool("sculpt_stroke", ok=False, name="Head", symmetry=["w"], strokes=[{"path": [[0, 0, 0]]}])
before = data(tool("export_model", output="models/head2.glb", objects=["Head"], budget="desktop"))["asset"]["stats"]["vertices"]
tool("sculpt_prepare", ok=False, name="Head", method="voxel", voxel_size=0.001)  # over the 2M vertex cap
after = data(tool("export_model", output="models/head2.glb", objects=["Head"], budget="desktop"))["asset"]["stats"]["vertices"]
assert before == after, ("a refused remesh changed the mesh", before, after)
tool("bake_normals", ok=False, high="Head", low="Head", output="textures/x.png")
tool("bake_normals", ok=False, high="Head", low="HeadLow", output="textures/x.png", size=1000)
tool("bake_normals", ok=False, high="Head", low="HeadLow", output="../x.png")
tool("toolsets", disable=["sculpt"])

# ---- Advanced toolset: type-checked access to all of Blender
tool("describe", ok=False, target="scene")  # hidden until enabled
tool("toolsets", enable=["advanced"])
tool("reset_scene")
tool("add_primitive", kind="cube", name="Card", size=2, location=[0, 0, 0])
types = data(tool("describe", types="modifier"))
assert types["n"] >= 50 and "BEVEL" in types["items"] and "NODES" in types["items"], types
assert "GeometryNodeSetPosition" in data(tool("describe", types="geometry_node", filter="position"))["items"]
sock = data(tool("describe", node="ShaderNodeMath"))
assert sock["inputs"][0]["type"] == "Float" and "operation" in sock["props"], sock
bevel = data(tool("describe", op="mesh.bevel"))
assert "offset" in bevel["props"] and bevel["props"]["offset"]["type"] == "float", bevel
ops = data(tool("describe", types="operators:mesh"))["items"]
assert "mesh.bevel" in ops and "mesh.subdivide" in ops, ops[:10]
for bad_target in ("texts", "scene/render/filepath", "objects/Card/nope", "window_managers"):
    tool("describe", ok=False, target=bad_target)

# set_props: checked against Blender's metadata, all or nothing
tool("set_props", target="scene/render", props={"resolution_x": 160, "resolution_y": 120, "resolution_percentage": 100})
tool("set_props", ok=False, target="scene/render", props={"filepath": "/etc/x"})
tool("set_camera", projection="perspective", location=[0, -6, 2], target=[0, 0, 0])
for blocked in ({"custom_bytecode": "shader x(){}"}, {"custom_filepath": "/etc/x.oso"}):  # OSL code, files
    why = tool("set_props", ok=False, target="scene/camera/data", props=blocked)["content"][0]["text"]
    assert "file path or code" in why, why
tool("set_props", ok=False, target="scene/render", props={"resolution_x": 640, "resolution_y": 1})
tool("set_props", ok=False, target="scene/render", props={"resolution_x": 640, "no_such_setting": 1})
tool("set_props", ok=False, target="scene/cycles", props={"device": "QUANTUM"})
r = data(tool("describe", target="scene/render", props=["resolution_x", "resolution_y"]))["props"]
assert r["resolution_x"]["value"] == 160 and r["resolution_y"]["value"] == 120, ("a refused set changed something", r)

# node graphs: a material built in one call, swapped in only when it all works
tool("node_graph", tree="materials/Glow", create=True, clear=True,
     nodes=[{"name": "em", "type": "ShaderNodeEmission", "inputs": {"Color": [0.1, 0.9, 0.2, 1], "Strength": 1.0}},
            {"name": "out", "type": "ShaderNodeOutputMaterial"}],
     links=[{"from": ["em", "Emission"], "to": ["out", "Surface"]}])
tool("set_props", target="objects/Card", props={"active_material": {"ref": "materials/Glow"}})
tool("node_graph", ok=False, tree="materials/Glow", nodes=[{"name": "osl", "type": "ShaderNodeScript"}])
tool("node_graph", ok=False, tree="materials/Glow", nodes=[{"name": "m", "type": "ShaderNodeMath"}],
     links=[{"from": ["m", "Value"], "to": ["ghost", "Surface"]}])
tool("node_graph", ok=False, tree="node_groups/Reader", create="geometry", nodes=[{"type": "GeometryNodeImportOBJ"}])
nodes = data(tool("describe", target="materials/Glow/node_tree/nodes"))
assert nodes["items"] == ["em", "out"], ("a failed graph edit changed the material", nodes)
tool("describe", ok=False, target="node_groups/Reader")  # the failed create left nothing behind

tool("set_camera", projection="orthographic", location=[0, -6, 0], target=[0, 0, 0], ortho_scale=4)
tool("set_world", color=[0, 0, 0], strength=0)
tool("render", output="renders/glow.png", engine="eevee", samples=2, width=64, height=64, look="standard")
rgb = png_rgb(os.path.join(ws, "renders/glow.png"))
cr, cg, cb = rgb[32][32]
assert cg > 220 and 70 < cr < 110 and 105 < cb < 145, ("node material not rendered (sRGB of 0.1, 0.9, 0.2)", cr, cg, cb)

# any modifier, rolled back on bad settings; Geometry Nodes with named inputs
tool("modifier", object="Card", type="BEVEL", props={"width": 0.1, "segments": 3, "limit_method": "ANGLE"})
tool("modifier", ok=False, object="Card", type="BEVEL", props={"segments": 500})  # past the soft range
tool("modifier", ok=False, object="Card", type="TELEPORT")
tool("modifier", ok=False, object="Card", type="SUBSURF", props={"levels": 2, "quality": "best"})
mods = data(tool("describe", target="objects/Card/modifiers"))
assert mods["items"] == ["Bevel"], ("a failed modifier stayed on the object", mods)
tool("node_graph", tree="node_groups/Lift", create="geometry",
     interface=[{"name": "Geometry", "in_out": "INPUT", "socket_type": "NodeSocketGeometry"},
                {"name": "Height", "in_out": "INPUT", "socket_type": "NodeSocketFloat", "default_value": 0.0},
                {"name": "Geometry", "in_out": "OUTPUT", "socket_type": "NodeSocketGeometry"}],
     nodes=[{"name": "in", "type": "NodeGroupInput"}, {"name": "out", "type": "NodeGroupOutput"},
            {"name": "move", "type": "GeometryNodeSetPosition"}, {"name": "xyz", "type": "ShaderNodeCombineXYZ"}],
     links=[{"from": ["in", "Geometry"], "to": ["move", "Geometry"]}, {"from": ["in", "Height"], "to": ["xyz", "Z"]},
            {"from": ["xyz", "Vector"], "to": ["move", "Offset"]}, {"from": ["move", "Geometry"], "to": ["out", "Geometry"]}])
tool("modifier", object="Card", type="NODES", props={"node_group": {"ref": "node_groups/Lift"}}, inputs={"Height": 0.75})
tool("modifier", ok=False, object="Card", type="NODES", props={"node_group": {"ref": "node_groups/Lift"}}, inputs={"Depth": 1})
st = data(tool("export_model", output="models/card.glb", objects=["Card"], budget="desktop"))["asset"]["stats"]
assert abs(st["bounds_max"][1] - 1.75) < 0.01, ("geometry nodes input not applied (glTF is Y-up)", st)

# constraints
tool("add_primitive", kind="ico_sphere", name="Ball", size=0.3, location=[2, 0, 0])
tool("constraint", object="Ball", type="COPY_LOCATION", props={"target": {"ref": "objects/Card"}, "use_z": False})
tool("constraint", ok=False, object="Ball", type="GLUE")
tool("constraint", ok=False, object="Ball", type="TRACK_TO", props={"target": {"ref": "materials/Glow"}})
cons = data(tool("describe", target="objects/Ball/constraints"))
assert cons["items"] == ["Copy Location"], cons

# operators: allowlisted, meshes restored on failure
v0 = data(tool("describe", target="meshes/Card", props=["vertices"]))["props"]["vertices"]["value"]["n"]
sub = data(tool("run_op", op="mesh.subdivide", objects=["Card"], mode="EDIT", select="all", props={"number_cuts": 2}))
assert sub["mesh"]["verts"] > v0, (v0, sub)
ext = data(tool("run_op", op="mesh.extrude_region_move", objects=["Card"], mode="EDIT", select="all",
                props={"TRANSFORM_OT_translate": {"value": [0, 0, 0.5]}}))
assert ext["mesh"]["verts"] > sub["mesh"]["verts"], ext
for bad_op in ("wm.save_as_mainfile", "node.add_node", "script.reload", "preferences.addon_enable",
               "export_scene.gltf", "image.save", "anim.driver_button_add", "mesh.nonexistent", "os.system",
               # presets write Python into the user's config; clipboard, assets and disk bakes
               "camera.preset_add", "font.text_paste", "object.paste_transform", "view3d.copybuffer",
               "node.add_group_asset", "collection.exporter_export", "fluid.bake_all", "ptcache.bake",
               "object.ocean_bake", "object.geometry_node_bake_single"):
    tool("run_op", ok=False, op=bad_op)
tool("run_op", ok=False, op="mesh.bevel", objects=["Card"])  # needs edit mode: poll fails
tool("run_op", ok=False, op="mesh.subdivide", objects=["Card"], mode="EDIT", props={"number_cuts": 5000})
after = data(tool("run_op", op="object.shade_smooth", objects=["Card"]))["mesh"]["verts"]
assert after == ext["mesh"]["verts"], ("a refused operator changed the mesh", after, ext)

# batch mixes them, one short line per step
b = tool("batch", steps=[{"tool": "set_props", "args": {"target": "objects/Ball", "props": {"hide_render": True}}},
                         {"tool": "describe", "args": {"target": "objects/Ball", "props": ["hide_render"]}}])
assert len(b["content"][0]["text"]) < 600, b["content"][0]["text"]

# ---- Native imports: one synthetic Gaussian per format, plus a regular triangle
import gzip
tool("reset_scene")
with open(os.path.join(ws, "triangle.ply"), "w") as f:
    f.write("ply\nformat ascii 1.0\nelement vertex 3\nproperty float x\nproperty float y\nproperty float z\n"
            "element face 1\nproperty list uchar int vertex_indices\nend_header\n0 0 0\n1 0 0\n0 1 0\n3 0 1 2\n")
with open(os.path.join(ws, "gaussian.ply"), "w") as f:
    f.write("ply\nformat ascii 1.0\nelement vertex 1\n")
    for field in "x y z nx ny nz f_dc_0 f_dc_1 f_dc_2 opacity scale_0 scale_1 scale_2 rot_0 rot_1 rot_2 rot_3".split():
        f.write(f"property float {field}\n")
    f.write("end_header\n0 0 0 0 0 0 0.1 0.2 0.3 5 -2 -2 -2 1 0 0 0\n")
with gzip.open(os.path.join(ws, "packed.spz"), "wb") as f:
    f.write(struct.pack("<4sIIBBBB", b"NGSP", 2, 1, 0, 12, 0, 0))
    f.write(bytes(9) + bytes([255, 128, 128, 128, 115, 115, 115, 128, 128, 128]))

def refuse_mesh_as_splat():
    def import_data():
        return [data(tool("describe", target=target))["items"] for target in ("objects", "meshes", "pointclouds")]
    before = import_data()
    why = tool("import_model", ok=False, path="triangle.ply", as_splat=True)["content"][0]["text"]
    assert "Gaussian splat" in why, why
    assert import_data() == before, "refused splat import changed objects or left geometry behind"

refuse_mesh_as_splat()  # No active object to restore in the empty scene.
assert data(tool("import_model", path="triangle.ply"))["imported"] == ["triangle"]
assert data(tool("list_objects"))["objects"][0]["type"] == "MESH"
status = data(tool("blender_status"))
importers = status["features"]["gaussian_splat_import"]
if status["version"][:2] >= [5, 3]:
    for file, options in [("gaussian.ply", {"as_splat": True}), ("packed.spz", {})]:
        name, = data(tool("import_model", path=file, **options))["imported"]
        cloud = data(tool("describe", target=f"objects/{name}/data", props=["type", "points", "attributes"]))
        assert cloud["type"] == "PointCloud" and cloud["props"]["type"]["value"] == "GAUSSIAN_SPLAT", cloud
        assert cloud["props"]["points"]["value"]["n"] == 1, cloud
        assert {"radiance:base", "scale", "rotation"} <= set(cloud["props"]["attributes"]["value"]["items"]), cloud
    assert importers == ["wm.ply_import", "wm.spz_import"], importers
else:
    assert importers == [], importers
    for file in ("gaussian.ply", "packed.spz"):
        why = tool("import_model", ok=False, path=file, as_splat=True)["content"][0]["text"]
        assert "Gaussian splat" in why, why

refuse_mesh_as_splat()  # Keep an existing mesh with the same name.
tool("toolsets", disable=["advanced"])

# ---- Animation toolset: rig, skin, keys, shape keys, NLA, bake, export
tool("armature_new", ok=False, name="Rig", bones=[{"name": "a", "head": [0, 0, 0], "tail": [0, 0, 1]}])  # hidden
tool("toolsets", enable=["animation", "advanced"])
tool("reset_scene")
# Component keys must leave their neighbors alone. A rejected first shape must leave the mesh bakeable.
tool("add_primitive", kind="cube", name="Probe")
tool("animate", target="objects/Probe", prop="location", index=0, keys=[[1, 0], [11, 10]], interpolation="LINEAR")
component = data(tool("animate", target="objects/Probe", prop="location", index=1, keys=[[1, 0], [11, 10]], interpolation="CONSTANT"))
tool("set_timeline", frame_start=6, frame_end=11)
assert data(tool("list_objects"))["objects"][0]["location"] == [5, 0, 0], "Y key changed X"
assert component["curves"] == 1, component
bad = tool("shape_key", ok=False, object="Probe", name="Empty", region={"min": [50] * 3, "max": [60] * 3})
assert "no vertices" in bad["content"][0]["text"], bad
assert data(tool("describe", target="shape_keys"))["items"] == [], "rejected shape left a Basis"
tool("modifier", object="Probe", type="WAVE")
tool("toolsets", enable=["vfx"])
assert data(tool("sim_to_keys", objects=["Probe"], frames=[1, 3]))["shape_keyed"] == {"Probe": 3}
tool("toolsets", disable=["vfx"])
tool("reset_scene")
tool("add_primitive", kind="cylinder", name="Limb", size=1, location=[0, 0, 1])
tool("set_props", target="objects/Limb", props={"scale": [0.2, 0.2, 1.0]})
tool("run_op", op="object.transform_apply", objects=["Limb"], props={"location": False, "rotation": False, "scale": True})
tool("run_op", op="mesh.subdivide", objects=["Limb"], mode="EDIT", select="all", props={"number_cuts": 8})
tool("armature_new", ok=False, name="Rig", bones=[{"name": "a", "head": [0, 0, 0], "tail": [0, 0, 1], "parent": "ghost"}])
tool("armature_new", ok=False, name="Rig", bones=[{"name": "a", "head": [0, 0, 0], "tail": [0, 0, 0]}])
tool("describe", ok=False, target="objects/Rig")  # refused calls made nothing
rig = data(tool("armature_new", name="Rig", bones=[
    {"name": "upper", "head": [0, 0, 0], "tail": [0, 0, 1]},
    {"name": "lower", "head": [0, 0, 1], "tail": [0, 0, 2], "parent": "upper", "connect": True}]))
assert rig["bones"] == ["upper", "lower"], rig
bind = data(tool("rig_bind", armature="Rig", meshes=["Limb"]))
wts = bind["meshes"]["Limb"]
assert wts["unweighted_vertices"] == 0 and all(n > 50 for n in wts["weighted"].values()), bind
tool("rig_bind", ok=False, armature="Rig", meshes=["Limb"])  # already bound
tool("pose_keys", ok=False, armature="Rig", keys=[{"frame": 1, "bones": {"ghost": {"rotation_deg": [0, 0, 0]}}}])
wave = data(tool("pose_keys", armature="Rig", action="Wave", interpolation="LINEAR", keys=[
    {"frame": 1, "bones": {"lower": {"rotation_deg": [0, 0, 0]}}},
    {"frame": 20, "bones": {"lower": {"rotation_deg": [90, 0, 0]}}},
    {"frame": 40, "bones": {"lower": {"rotation_deg": [0, 0, 0]}}}]))
assert wave["action"] == "Wave" and wave["keys"] == 3, wave
sk = data(tool("shape_key", object="Limb", name="Bulge", scale=1.8, region={"min": [-1, -1, 0.8], "max": [1, 1, 1.2]}, falloff=0.3))
assert sk["moved_vertices"] > 50, sk
tool("shape_key", ok=False, object="Limb", name="Bulge", offset=[0, 0, 1])
tool("shape_key", ok=False, object="Limb", name="Nothing", offset=[0, 0, 1], region={"min": [5, 5, 5], "max": [6, 6, 6]})
tool("animate", target=sk["animate_with"]["target"], prop="value", keys=[[1, 0], [20, 1], [40, 0]], interpolation="SINE")
tool("animate", ok=False, target=sk["animate_with"]["target"], prop="value", keys=[[1, 4]])
tool("animate", ok=False, target="objects/Limb", prop="name", keys=[[1, "x"]])
tool("animate", ok=False, target="scene/render", prop="filepath", keys=[[1, "/etc"]])
tool("set_props", target="scene", props={"frame_current": 20})
mid = data(tool("export_model", output="models/limb_mid.glb", objects=["Limb"], budget="desktop", animations=False))["asset"]["stats"]
assert max(mid["bounds_max"][2], -mid["bounds_min"][2]) > 0.4, ("bone key did not bend the mesh (rest is 0.18)", mid)
tool("set_props", target="scene", props={"frame_current": 1})
lim = data(tool("export_model", output="models/limb.glb", objects=["Limb"], budget="desktop"))["asset"]
assert "Rig" in lim["stats"]["objects"], ("armature missing from the export", lim["stats"])
info = data(tool("anim_info", object="Rig"))["object"]
assert info["action"] == "Wave" and len(info["bones"]) == 2, info
strip = data(tool("nla_strip", object="Rig", action="Wave", track="Base", repeat=2))
assert strip["frames"] == [1.0, 79.0], strip
tool("nla_strip", ok=False, object="Rig", action="Ghost")
baked = data(tool("bake_anim", object="Rig", start=1, end=40, action="WaveBaked"))
assert baked["channels"] >= 6, baked
tool("set_camera", location=[0, -7, 1], target=[0, 0, 1])
# turntable must not move the camera: frame 1 looks the same before and after
tool("toolsets", enable=["render"])
shot = dict(format="png", start=1, end=1, engine="eevee", samples=1, width=48, height=48)
tool("render_animation", frames="renders/tt_before_", **shot)
tt = data(tool("turntable", target="Limb", frames=48))
tool("render_animation", frames="renders/tt_after_", **shot)
c0 = png_rgb(os.path.join(ws, "renders/tt_before_0001.png"))
c1 = png_rgb(os.path.join(ws, "renders/tt_after_0001.png"))
bg = c0[0][0]
cover = sum(max(abs(a - b) for a, b in zip(px, bg)) > 6 for r in c0 for px in r)
moved = sum(max(abs(a - b) for a, b in zip(x, y)) > 6 for r0, r1 in zip(c0, c1) for x, y in zip(r0, r1))
assert cover >= 10 and moved <= cover * 0.1, ("turntable moved the camera", cover, moved)
# sprites right after a turntable (camera parented to the pivot) still frame the object
before_cam = data(tool("list_objects"))
tool("render_sprites", output="sprites/limb.png", objects=["Limb"], directions=4, frame_size=48, samples=1, engine="eevee")
sprite_edges_clear("sprites/limb.png", 48)
assert data(tool("list_objects")) == before_cam, "render_sprites changed the scene"
tool("toolsets", disable=["render"])
tool("turntable", ok=False, target="Limb", frames=48)  # pivot exists
assert tt["frames"] == [1, 48], tt
tool("toolsets", disable=["animation", "advanced"])

# ---- Modeling and UV toolsets
if os.environ.get("BLENDER_PATH"):
    subprocess.run([os.environ["BLENDER_PATH"], "--background", "--factory-startup", "--disable-autoexec",
                    "--python-exit-code", "1", "--python", os.path.join(os.path.dirname(__file__), "model_integrity.py")], check=True)
else:
    print("Set BLENDER_PATH to also check mesh element IDs, F-curves and UV coordinates in Blender")
tool("mesh_edit", ok=False, object="Limb", steps=[{"op": "select"}])  # hidden
tool("toolsets", enable=["modeling", "uv"])
tool("reset_scene")
tool("add_primitive", kind="cube", name="Crate2", size=2, location=[0, 0, 1])
inventory = data(tool("list_objects"))
bad = tool("mesh_edit", ok=False, object="Crate2", steps=[{"op": "select", "by": "indices", "indices": [0]},
           {"op": "separate", "name": "Panel"}, {"op": "select", "mode": "edge", "by": "indices", "indices": [12]}])
assert "steps[2].indices" in bad["content"][0]["text"], bad
assert data(tool("list_objects")) == inventory and data(tool("mesh_info", object="Crate2"))["faces"] == 6
ed = data(tool("mesh_edit", object="Crate2", steps=[
    {"op": "select", "by": "normal", "direction": [0, 0, 1]},
    {"op": "inset", "thickness": 0.2},
    {"op": "extrude", "distance": -0.3},
    {"op": "select", "by": "sharp", "angle_deg": 30, "mode": "edge"},
    {"op": "bevel", "offset": 0.03, "segments": 2}]))
assert ed["faces"] > 50 and len(ed["steps"]) == 5, ed
health = data(tool("mesh_info", object="Crate2"))
assert health["watertight"] and health["normals_outward"] and health["loose_verts"] == 0, health
assert abs(health["bounds_max"][2] - 2) < 1e-3, ("the inset/extrude went in, not out", health)
before = health["faces"]
tool("mesh_edit", ok=False, object="Crate2", steps=[{"op": "select", "by": "all"}, {"op": "subdivide", "cuts": 2}, {"op": "teleport"}])
tool("mesh_edit", ok=False, object="Crate2", steps=[{"op": "extrude", "distnce": 1}])
tool("mesh_edit", ok=False, object="Crate2", steps=[{"op": "select", "by": "indices", "indices": [10 ** 6]}])
tool("mesh_edit", ok=False, object="Crate2", steps=[{"op": "bisect", "normal": [0, 0, 0]}])
assert data(tool("mesh_info", object="Crate2"))["faces"] == before, "a failed mesh_edit changed the mesh"
tet = data(tool("mesh_from_data", name="Tet", vertices=[[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
                faces=[[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]], location=[3, 0, 0]))
assert tet["faces"] == 4 and data(tool("mesh_info", object="Tet"))["watertight"], tet
tool("mesh_from_data", ok=False, name="Bad", vertices=[[0, 0, 0]], faces=[[0, 1, 2]])
tool("curve_new", name="Cable", points=[[-2, -1, 0], [-1, -1, 1], [0, -1, 0.5], [1, -1, 1]], bevel_depth=0.05)
cab = data(tool("convert", object="Cable"))
assert cab["type"] == "MESH" and cab["faces"] > 100, cab
tool("text_new", name="Sign", text="ZIBBLE", size=0.5, extrude=0.05, location=[0, -2, 1], rotation_deg=[90, 0, 0])
assert data(tool("convert", object="Sign"))["faces"] > 500
tool("add_primitive", kind="uv_sphere", name="Scoop", size=1.4, location=[0, 0, 2])
cut = data(tool("boolean", object="Crate2", cutter="Scoop"))
assert cut["faces"][1] > cut["faces"][0], cut
assert data(tool("mesh_info", object="Crate2"))["watertight"], "boolean left holes"
tool("boolean", ok=False, object="Crate2", cutter="Crate2")
uvr = data(tool("uv_unwrap", objects=["Crate2"], method="smart", seams_from_sharp=40, margin=0.01))["objects"][0]
# Unknown overlap must never count as a clean unwrap.
assert uvr["islands"] >= 6 and uvr["overlapping"] is False and uvr["out_of_bounds"] == 0 and uvr["coverage"] > 0.3, uvr
td = data(tool("uv_unwrap", objects=["Crate2", "Tet"], method="smart", texel_density=200, texture_size=1024))["objects"]
assert all(abs(x["texel_density_px_per_m"] - 200) < 2 for x in td), td
tool("uv_unwrap", objects=["Crate2"], method="smart")
tool("uv_unwrap", ok=False, objects=["Crate2"], method="teleport")
tool("uv_unwrap", ok=False, objects=["Cable", "Ghost"])
tool("uv_checker", objects=["Crate2"])
tool("set_camera", location=[4, -4, 3.5], target=[0, 0, 1])
tool("render", output="renders/crate2_checker.png", engine="eevee", samples=4, width=256, height=256)
# Keep the checker attached so Bevy has real PNG and JPEG color maps to decode.
for fmt, mime, signature in [("AUTO", "image/png", b"\x89PNG\r\n\x1a\n"), ("JPEG", "image/jpeg", b"\xff\xd8\xff")]:
    path = f"models/checker-{fmt.lower()}.glb"
    tool("export_model", output=path, objects=["Crate2"], texture_format=fmt)
    glb = open(os.path.join(ws, path), "rb").read()
    jlen = struct.unpack_from("<I", glb, 12)[0]
    gltf = json.loads(glb[20:20 + jlen])
    texture = gltf["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
    image = gltf["images"][gltf["textures"][texture]["source"]]
    offset = 28 + jlen + gltf["bufferViews"][image["bufferView"]].get("byteOffset", 0)
    assert image["mimeType"] == mime and glb.startswith(signature, offset), (fmt, image)
tool("uv_checker", objects=["Crate2"], on=False)
prop = data(tool("export_model", output="models/crate2.glb", objects=["Crate2"], budget="phone"))["asset"]
assert prop["budget"]["pass"], prop["budget"]
tool("toolsets", disable=["modeling", "uv"])

# ---- Render toolset: lights, world, lens, settings, compositor, passes, animation
tool("toolsets", enable=["render"])
tool("add_light", kind="point", name="Rig Practical", energy=0)
tool("light_rig", preset="three_point", target="Crate2", kelvin=4500)
rig = data(tool("light_rig", preset="studio", target="Crate2"))
assert len(rig["lights"]) == 4, rig
assert set(rig["replaced"]) == {"Rig Key", "Rig Fill", "Rig Rim"}, rig
assert any(o["name"] == "Rig Practical" for o in data(tool("list_objects"))["objects"])
tool("light_rig", ok=False, preset="disco")
tool("world_sky", kind="sky", sun_elevation_deg=20)
tool("world_sky", kind="gradient", top=[0.1, 0.2, 0.6])
tool("world_sky", ok=False, kind="hdri", image="textures/missing.hdr")
tool("world_sky", ok=False, kind="hdri", image="../outside.hdr")
tool("camera_lens", lens_mm=50, dof={"focus_object": "Crate2", "fstop": 2.8})
tool("camera_lens", ok=False, clip=[10, 1])
tool("camera_lens", ok=False, dof={"fstop": 2.8, "distance": "near"})
tool("render_settings", fps=12, frame_range=[1, 4], contrast="high", exposure=0.2)
tool("render_settings", ok=False)
tool("render_settings", ok=False, contrast="neon")
# a full-strength red tint must reach the saved image
tool("world_sky", kind="color", color=[1, 1, 1], strength=1)
tool("compositor", effects=[{"effect": "tint", "color": [1, 0, 0], "amount": 1}])
tool("render", output="renders/tint.png", engine="eevee", samples=2, width=64, height=64, look="standard")
tr, tg, tb = png_rgb(os.path.join(ws, "renders/tint.png"))[2][2]
assert tr > 150 and tg < 80 and tb < 80, ("compositor tint not applied", tr, tg, tb)
chain = data(tool("compositor", effects=[{"effect": "glare", "type": "fog_glow", "threshold": 0.5}, {"effect": "vignette", "strength": 0.7},
                                          {"effect": "color_balance", "gain": [1.1, 1, 0.9]}, {"effect": "lens", "dispersion": 0.03},
                                          {"effect": "sharpen"}, {"effect": "denoise"}]))
assert chain["nodes"] >= 8, chain
tool("compositor", ok=False, effects=[{"effect": "glare", "typo": 1}])
tool("compositor", ok=False, effects=[{"effect": "explode"}])
assert data(tool("compositor", effects=[]))["compositor"] == "off"
ps = data(tool("render_passes", output="passes/crate.exr", passes=["z", "normal", "mist", "cryptomatte_object"],
               engine="cycles", samples=2, width=64, height=64))
for ch in ["ViewLayer.Depth.Z", "ViewLayer.Normal.X", "ViewLayer.Mist.Z", "ViewLayer.CryptoObject00.r"]:
    assert ch in ps["channels"], (ch, ps["channels"])
tool("render_passes", ok=False, output="passes/x.exr", passes=["xray"])
tool("render_passes", ok=False, output="passes/x.png", passes=["z"])
vid = data(tool("render_animation", video="anim/crate.mp4", start=1, end=3, engine="eevee", samples=1, width=64, height=64))
assert vid["frames"] == 3 and vid["bytes"] > 1000, vid
with open(os.path.join(ws, "anim/crate.mp4"), "rb") as f:
    assert f.read(12)[4:8] == b"ftyp", "not an MP4"
tool("toolsets", enable=["advanced"])
base_before = data(tool("describe", target="scene/render", props=["fps_base"]))["props"]["fps_base"]["value"]
tool("set_props", target="scene/render", props={"fps_base": 1.00004})
custom_rate = data(tool("render_animation", video="anim/custom-rate.mp4", start=1, end=2, fps=24,
                        engine="eevee", samples=1, width=32, height=32))
assert custom_rate["fps"] == 24 and abs(custom_rate["fps_base"] - 1.00004) < 0.000001, custom_rate
tool("set_props", target="scene/render", props={"fps_base": base_before})
seq = data(tool("render_animation", frames="anim/crate_", format="png", start=1, end=2, engine="eevee", samples=1, width=32, height=32))
assert seq["written"] == 2, seq
# Only files actually written by this call count, even if the prefix is reused.
with open(os.path.join(ws, "anim/crate_notes.txt"), "w") as f:
    f.write("unrelated")
take = dict(frames="anim/crate_", engine="eevee", samples=1, width=32, height=32)
again = data(tool("render_animation", **take, start=1, end=1))
assert again["written"] == 1 and again["files"] == ["anim/crate_0001.png"], again
jpeg = data(tool("render_animation", **take, start=1, end=1, format="jpeg"))
assert jpeg["written"] == 1 and jpeg["files"] == ["anim/crate_0001.jpg"], jpeg
assert os.path.isfile(os.path.join(ws, "anim/crate_0001.jpg"))
tool("set_props", target="scene/render", props={"use_overwrite": False})
partial = data(tool("render_animation", **take, start=2, end=4, step=2))
assert partial["frames"] == 2 and partial["written"] == 1 and partial["files"] == ["anim/crate_0004.png"], partial
assert os.path.isfile(os.path.join(ws, "anim/crate_0004.png"))
skipped = data(tool("render_animation", **take, start=2, end=4, step=2))
assert skipped["written"] == 0 and skipped["files"] == [], skipped
tool("set_props", target="scene/render", props={"use_overwrite": True})
tool("set_props", target="scene/render", props={"use_multiview": True})
tool("set_props", target="scene/render/image_settings", props={"views_format": "INDIVIDUAL"})
stereo = data(tool("render_animation", **take, start=1, end=2))
eyes = [f"anim/crate_{f:04d}_{eye}.png" for f in (1, 2) for eye in ("L", "R")]
assert stereo["frames"] == 2 and stereo["written"] == 4 and stereo["files"] == eyes, stereo
assert all(os.path.isfile(os.path.join(ws, path)) for path in eyes)
sequence_engine = data(tool("describe", target="scene/render", props=["engine"]))
for suffix in ("_L", "_l") if sys.platform in ("darwin", "win32") else ("_L",):
    tool("set_props", target="scene/render/views/right", props={"file_suffix": suffix})
    clash = tool("render_animation", ok=False, frames="anim/conflict_", start=1, end=2,
                 engine="cycles", device="cpu", samples=1, width=32, height=32)
    assert "collide" in clash["content"][0]["text"], clash
    assert not any(f.startswith("conflict_") for f in os.listdir(os.path.join(ws, "anim")))
    assert data(tool("describe", target="scene/render", props=["engine"])) == sequence_engine
tool("set_props", target="scene/render/views/right", props={"file_suffix": "_R"})
tool("set_props", target="scene/render/image_settings", props={"views_format": "STEREO_3D"})
packed = data(tool("render_animation", **take, start=3, end=3))
assert packed["written"] == 1 and packed["files"] == ["anim/crate_0003.png"], packed
tool("set_props", target="scene/render", props={"use_multiview": False})
tool("toolsets", disable=["advanced"])
tool("render_animation", ok=False, video="anim/x.mp4", frames="anim/x_")
tool("render_animation", ok=False, video="anim/x.avi")
tool("render_animation", ok=False, frames="../anim/x_")
tool("toolsets", disable=["render"])

# ---- VFX toolset: rigid bodies, joints, cloth, particles, fields, ocean, bake, sims to engine data
tool("toolsets", enable=["vfx", "modeling"])
tool("add_primitive", kind="plane", name="Ground", size=12, location=[20, 0, 0])
tool("add_primitive", kind="cube", name="CrateA", size=0.5, location=[20, 0, 2])
tool("add_primitive", kind="cube", name="CrateB", size=0.5, location=[20.2, 0, 3])
rb = data(tool("rigid_body", objects=["CrateA", "CrateB"], mass=2, bounce=0.2, frames=[1, 30]))
assert rb["world_frames"] == [1, 30], rb
tool("rigid_body", objects=["Ground"], type="passive", shape="mesh")
tool("rigid_body", ok=False, objects=["Ground"], shape="blob")
tool("rigid_body", ok=False, objects=["Ghost"])
tool("rigid_connect", a="CrateA", b="CrateB", type="fixed", break_threshold=5)
tool("rigid_connect", ok=False, a="CrateA", b="CrateA")
tool("add_primitive", kind="plane", name="Banner", size=2, location=[23, 0, 2])
tool("mesh_edit", object="Banner", steps=[{"op": "select", "by": "all"}, {"op": "subdivide", "cuts": 10}])
cl = data(tool("cloth", object="Banner", preset="silk", pin_top=0.1, pin_axis="y"))
assert cl["pinned"] >= 12, cl
tool("cloth", ok=False, object="Banner", pin_group="nope")
tool("collision", objects=["Ground"], friction=5)
tool("add_primitive", kind="ico_sphere", name="Pebble", size=0.05, location=[20, 6, 0])
tool("add_primitive", kind="plane", name="Chute", size=1, location=[18, 0, 3])
tool("particles", emitter="Chute", count=40, emit_frames=[1, 15], lifetime=40, velocity=1, render="object", instance="Pebble", rotate=True)
tool("particles", ok=False, emitter="Chute", render="object")
tool("particles", ok=False, emitter="Chute", render="object", instance="Chute")
tool("force_field", name="Breeze", kind="wind", strength=2, rotation_deg=[0, 90, 0])
tool("force_field", ok=False, name="Breeze")
tool("ocean", object="Sea", resolution=4, frames=[1, 30], choppiness=1.5, foam=0.3)
info = data(tool("physics_info"))
kinds = {o["object"]: o["physics"] for o in info["objects"]}
assert "rigid_body:active" in kinds["CrateA"] and "cloth" in kinds["Banner"] and "ocean" in kinds["Sea"], kinds
sea = data(tool("sim_to_keys", objects=["Sea"], frames=[1, 3]))
assert sea["shape_keyed"] == {"Sea": 3}, sea
tool("export_model", output="models/ocean.glb", objects=["Sea"])
with open(os.path.join(ws, "models/ocean.glb"), "rb") as stream:
    glb = stream.read()
ocean = json.loads(glb[20:20 + struct.unpack("<I", glb[12:16])[0]])
assert len(ocean["meshes"][0]["primitives"][0]["targets"]) == 3
assert any(channel["target"]["path"] == "weights" for anim in ocean["animations"] for channel in anim["channels"])
bk = data(tool("bake_physics", frames=[1, 30]))
last = {r["object"]: r for r in bk["at_last_frame"]}
assert last["CrateB"]["location"][2] < 1.5, ("rigid body did not fall", last["CrateB"])
assert last["Chute"]["particles_alive"] > 0, last["Chute"]
assert last["Banner"]["z_range"][0] < 1.9, ("cloth did not drape", last["Banner"])
po = data(tool("particles_to_objects", emitter="Chute", frame=15))
assert po["objects"] > 5 and po["scale_range"][0] > 0.5, po  # copies keep the instance's own size
tool("add_primitive", kind="plane", name="Meadow", size=4, location=[40, 40, 0])
tool("particles", emitter="Meadow", kind="hair", count=12, hair_length=0.5, size=0.8, render="object", instance="Pebble", name="Stones")
ms = data(tool("particles_to_objects", emitter="Meadow", collection="Stones"))
assert ms["objects"] == 12 and 0.79 < ms["scale_range"][0] <= ms["scale_range"][1] < 0.81, ms  # hair scatter: size = copy scale
tool("particles", emitter="Meadow", name="Stones", remove=True)
tool("sim_to_keys", ok=False, objects=["Ground"])
sk = data(tool("sim_to_keys", objects=["CrateA", "CrateB", "Banner"], frames=[1, 30], step=3))
assert sk["rigid_keyed"] == ["CrateA", "CrateB"] and sk["shape_keyed"]["Banner"] == 10, sk
tool("export_model", output="models/vfx.glb", objects=["CrateA", "CrateB", "Banner"])
tool("add_primitive", kind="cube", name="SmokeBox", size=2, location=[30, 0, 1])
tool("add_primitive", kind="ico_sphere", name="Burner", size=0.3, location=[30, 0, 0.4])
tool("fluid", ok=False, domain="SmokeBox", kind="gas", flows=[{"object": "Burner", "kind": "liquid"}])
tool("fluid", ok=False, domain="SmokeBox", flows=[{"object": "Burner", "bogus": 1}])
tool("fluid", ok=False, domain="SmokeBox", flows=[{"object": "SmokeBox"}])
smoke = dict(domain="SmokeBox", kind="gas", resolution=16, frames=[1, 5], flows=[{"object": "Burner", "kind": "both", "fuel": 1.5}])
# The bpy wheel (tests/fake-blender.sh) has no Blender binary, so fluids are refused there.
# A real Blender app bakes them. BGMCP_BPY_MODULE=1/0 overrides the guess.
BPY_MODULE = os.environ.get(
    "BGMCP_BPY_MODULE", "1" if "fake-blender" in os.environ.get("BLENDER_PATH", "") else "0"
) == "1"
if BPY_MODULE:
    tool("fluid", ok=False, **smoke)  # Mantaflow aborts inside the bpy module, so it is refused before any change
else:
    assert data(tool("fluid", **smoke))["flows"] == ["Burner"]
    assert data(tool("bake_physics", frames=[1, 5]))["fluids"] == ["SmokeBox"]
    vdbs = [f for _, _, fs in os.walk(os.path.join(ws, ".bgmcp-cache")) for f in fs if f.endswith(".vdb")]
    assert len(vdbs) >= 5, ("fluid bake wrote no smoke data", vdbs)
tool("toolsets", disable=["vfx", "modeling"])

# ---- Tracking toolset: footage with parallax, feature tracking, empty, masks, comp, camera solve
tool("toolsets", enable=["tracking", "render", "uv"])
rnd = __import__("random").Random(3)
feats = []
for i in range(9):
    fname = f"Feat{i}"
    tool("add_primitive", kind="cube", name=fname, size=0.8,
         location=[100 + rnd.uniform(-3, 3), rnd.uniform(2, 10), rnd.uniform(-1.5, 1.5)],
         rotation_deg=[rnd.uniform(0, 60), rnd.uniform(0, 60), rnd.uniform(0, 60)])
    feats.append(fname)
tool("uv_unwrap", objects=feats, method="cube")
tool("uv_checker", objects=feats)
tool("world_sky", kind="color", color=[1, 1, 1], strength=1)
tool("set_camera", location=[98.8, -4, 0], target=[98.8, 6, 0], lens_mm=35)
tool("keyframe", name="Camera", frame=1, location=[98.8, -4, 0])
tool("keyframe", name="Camera", frame=24, location=[101.2, -4, 0.3])
tool("render_animation", frames="footage/shot_", format="png", start=1, end=24, engine="eevee", samples=1, width=480, height=270)
cl = data(tool("clip_load", path="footage/shot_0001.png", name="Shot"))
assert cl["frames"] == 24 and cl["source"] == "sequence", cl
tool("clip_load", ok=False, path="footage/missing_0001.png")
tool("clip_load", ok=False, path="../outside.png")
tf = data(tool("track_features", clip="Shot", count=80, min_correlation=0.75))
assert tf["tracks"] >= 12 and tf["tracked_to_end"] >= 8, tf
full = [d for d in tf["details"] if d["frames"] == [1, 24]]
assert all(d["moved_px"][0] < -20 for d in full), ("camera moved right, so features must move left", full[:3])
tool("track_features", ok=False, clip="Shot", frames=[5, 3])
tool("track_features", ok=False, clip="Nope")
data(tool("clean_tracks", clip="Shot", min_frames=10))
emp = data(tool("track_to_empty", clip="Shot", track=full[0]["track"], distance=5))
assert emp["keys"] == 24, emp
tool("track_to_empty", ok=False, clip="Shot", track="NoSuchTrack")
tool("mask", name="Hole", shapes=[{"kind": "circle", "center": [0.5, 0.5], "radius": 0.2},
                                  {"kind": "rect", "center": [0.5, 0.5], "size": [0.05, 0.05], "mode": "subtract"}])
tool("mask", ok=False, name="Hole", shapes=[{"kind": "circle"}])
tool("mask", ok=False, name="Bad", shapes=[{"kind": "polygon", "points": [[0, 0], [1, 1]]}])
tool("mask", ok=False, name="Bad", shapes=[{"kind": "circle", "follow": {"clip": "Shot", "track": "Ghost"}}])
fm = data(tool("mask", name="Follow", shapes=[{"kind": "circle", "radius": 0.05, "follow": {"clip": "Shot", "track": full[0]["track"]}}]))
assert fm["points"] == 4, fm
tool("compositor", effects=[{"effect": "mask", "mask": "Hole"}])
tool("render", output="renders/mask.png", engine="eevee", samples=1, width=96, height=96)
mw, mh, ma = png_alpha(os.path.join(ws, "renders/mask.png"))
assert ma[mh // 2 - 12][mw // 2] > 240 and ma[2][2] < 15 and ma[mh // 2][mw // 2] < 15, ("mask alpha wrong", ma[mh // 2 - 12][mw // 2], ma[2][2], ma[mh // 2][mw // 2])
tool("compositor", effects=[{"effect": "over_clip", "clip": "Shot"}, {"effect": "vignette"}])
tool("compositor", source={"clip": "Shot"}, effects=[{"effect": "keying", "color": [0, 1, 0]}])
tool("compositor", ok=False, effects=[{"effect": "mask", "mask": "Nope"}])
tool("compositor", ok=False, source={"clip": "Nope"}, effects=[{"effect": "denoise"}])
tool("compositor", effects=[])
sol = data(tool("solve_camera", clip="Shot", focal_mm=35, sensor_mm=36, max_track_error_px=2, setup_scene=False))
assert sol["solve_error_px"] < 1 and sol["cameras"] >= 20, sol
info = data(tool("track_info", clip="Shot"))
assert info["solved"] and info["tracks"] >= 8, info
tool("toolsets", disable=["tracking", "render", "uv"])

# ---- Video toolset: storyboard + animatic, strips, edits, transitions, export with sound
tool("toolsets", enable=["video", "render"])
import wave, struct, math as _m
os.makedirs(os.path.join(ws, "audio"), exist_ok=True)
with wave.open(os.path.join(ws, "audio/tone.wav"), "wb") as wv:
    wv.setnchannels(1); wv.setsampwidth(2); wv.setframerate(22050)
    wv.writeframes(b"".join(struct.pack("<h", int(6000 * _m.sin(i * 440 * 2 * _m.pi / 22050))) for i in range(22050 * 2)))
sb = data(tool("storyboard", shots=[{"name": "Wide", "length": 12, "location": [100, -12, 3], "target": [100, 5, 0], "caption": "Wide: the field"},
                                    {"name": "Close", "length": 12, "location": [100, -2, 0.5], "target": [100, 5, 0], "lens_mm": 85, "caption": "Close up"}],
               animatic="Animatic", crossfade=4))
assert [x["frames"] for x in sb["shots"]] == [[1, 12], [13, 24]] and sb["animatic"] == "Animatic", sb
main_scene = sb["scene"]
tool("storyboard", ok=False, shots=[{"name": "A"}, {"name": "A"}])
tool("storyboard", ok=False, shots=[{"name": "A", "zoom": 2}])
tool("scene_use", name="Animatic")
tool("scene_use", ok=False, name="NoSuchScene")
vi = data(tool("vse_info"))
kinds = sorted(x["type"] for x in vi["strips"])
assert kinds == ["cross", "scene", "scene", "text", "text"], kinds
tool("strip_add", kind="sound", name="Music", path="audio/tone.wav", channel=6, start=1)
tool("strip_add", kind="image", name="Footage", path="footage/shot_0001.png", sequence=True, channel=7, start=1)
tool("strip_edit", name="Footage", opacity=0.3, blend="screen", transform={"scale": [0.5, 0.5], "offset": [20, 10]},
     modifiers=[{"type": "bright_contrast", "bright": 5, "contrast": 10}])
tool("strip_add", kind="movie", name="CrateClip", path="anim/crate.mp4", channel=8, start=20)
tool("strip_add", kind="text", name="Title", text="ZIBBLE", channel=9, start=1, length=10, font_size=40, location=[0.5, 0.5], outline=True)
tool("strip_add", ok=False, kind="sound", name="Missing", path="audio/missing.wav")
tool("strip_add", ok=False, kind="text", name="Title", text="dup")
tool("strip_add", ok=False, kind="scene", name="Self", scene="Animatic")
tool("strip_edit", name="Music", fade_in=6, fade_out=6, volume=0.8)
tool("strip_edit", ok=False, name="Music")
tool("strip_edit", ok=False, name="Title", pan=1)
sp = data(tool("strip_split", name="Music", frame=12))
assert sp["left"]["frames"] == [1, 12] and sp["right"]["frames"][0] == 12, sp
tool("strip_split", ok=False, name="Music", frame=400)
tool("strip_add", kind="color", name="Red", channel=10, start=1, length=10, color=[1, 0, 0])
tool("strip_add", kind="color", name="Blue", channel=10, start=11, length=10, color=[0, 0, 1])
tr = data(tool("transition", **{"from": "Red", "to": "Blue", "kind": "wipe", "length": 4}))
assert tr["frames"] == [7, 11], tr
tool("strip_edit", name="Red", remove=True)
tool("markers", add=[{"name": "beat", "frame": 6}])
cut = data(tool("render_animation", video="anim/animatic.mp4", engine="workbench", width=160, height=90))
assert cut["frames"] >= 24, cut
import shutil, subprocess
if shutil.which("ffprobe"):
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", os.path.join(ws, "anim/animatic.mp4")],
                           capture_output=True, text=True).stdout.split()
    assert "video" in probe and "audio" in probe, ("animatic should carry the music", probe)

# Stepping a movie shortens the picture while the soundtrack keeps running.
tool("scene_use", name="Turn", create=True)
tool("set_timeline", frame_start=1, frame_end=48, fps=24)
tool("add_primitive", kind="cube", name="Spinner")
tool("keyframe", name="Spinner", frame=1, rotation_deg=[0, 0, 0])
tool("keyframe", name="Spinner", frame=48, rotation_deg=[0, 0, 180])
tool("set_camera", location=[0, -3, 1], target=[0, 0, 0])
tool("add_light", kind="point", name="Rim", location=[2, -2, 2], energy=200)
device = data(tool("gpu_info"))
small = dict(engine="cycles", device=device["device"].lower(), samples=1, width=64, height=64)
# Configure the source scene for good. A scene strip uses its own Cycles device and samples.
still = data(tool("render", output="anim/spinner.png", denoise=False, look="standard", isolated=False, **small))
assert still["device"]["backend"] == device["backend"], still
tool("scene_use", name="Sync", create=True)
tool("strip_add", kind="scene", name="Turntable", channel=1, start=1, scene="Turn")
with wave.open(os.path.join(ws, "audio/cue.wav"), "wb") as wv:
    wv.setnchannels(1); wv.setsampwidth(2); wv.setframerate(48000)
    wv.writeframes(b"".join(struct.pack("<h", int(12000 * _m.sin(i * 440 * 2 * _m.pi / 48000))) for i in range(6000)))
for frame in (13, 37):
    tool("strip_add", kind="color", name=f"Flash{frame}", channel=2, start=frame, length=3, color=[1, 1, 1])
    tool("strip_add", kind="sound", name=f"Beep{frame}", channel=3, start=frame, path="audio/cue.wav")
blocked = tool("render_animation", ok=False, video="blocked/fast.mp4", step=2, **small)
assert "step=1" in blocked["content"][0]["text"] and not os.path.exists(os.path.join(ws, "blocked")), blocked
cue = data(tool("render_animation", video="anim/cues.mp4", step=1, **small))
assert cue["frames"] == 48 and cue["device"] == device["device"], cue
if shutil.which("ffmpeg"):
    decoder = ["ffmpeg", "-v", "error", "-i", os.path.join(ws, "anim/cues.mp4")]
    video = subprocess.check_output(decoder + ["-vf", "scale=1:1", "-pix_fmt", "gray", "-f", "rawvideo", "-"])
    audio = subprocess.check_output(decoder + ["-ac", "1", "-ar", "48000", "-f", "u8", "-"])
    flashes = [i + 1 for i, level in enumerate(video) if level > 128]
    # Each frame spans 2,000 samples. Ignore low-level AAC ringing near each tone.
    beeps = [i // 2000 + 1 for i in range(0, len(audio), 2000)
             if sum(abs(x - 128) for x in audio[i:i+2000]) > 5 * 2000]
    assert len(video) == 48 and flashes == beeps == [13, 14, 15, 37, 38, 39], (len(video), flashes, beeps)
tool("scene_use", name=main_scene)
tool("toolsets", disable=["video", "render"])

# sandbox: these must all fail
tool("export_model", ok=False, output="../escape.glb")
tool("export_model", ok=False, output="/tmp/escape.glb")
tool("render", ok=False, output="renders/x.png", width=100000)
tool("add_primitive", ok=False, kind="cube", name="X", python="import os")
tool("import_model", ok=False, path="models/missing.glb")
r = rpc("tools/call", {"name": "run_python", "arguments": {"code": "1"}})
assert "error" in r, r

tool("save_blend", output="crate.blend")
ls = data(tool("list_workspace"))["files"]
paths = sorted(f["path"] for f in ls)
print("\n".join(paths))
for need in ["models/crate.glb", "models/crate.asset.json", "sprites/crate.png", "sprites/crate.json", "sprites/crate.asset.json"]:
    assert need in paths, need
assert not any(x.startswith(".bgmcp") for x in paths), paths
tool("render", ok=False, output=".bgmcp-previews/x.png")
p.stdin.close(); p.wait(timeout=60)

# --structured brings back structuredContent; --toolsets limits the list
p = subprocess.Popen([exe, "serve", "--workspace", ws, "--structured"], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, text=True)
rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "0"}})
r = rpc("tools/call", {"name": "list_workspace", "arguments": {}})["result"]
assert "structuredContent" in r, r
p.stdin.close(); p.wait(timeout=60)

# Isolate bridge request IDs from the rest of the suite for byte-exact size checks.
# In a folder of its own: here, a busy computer may have left steps to replay, and each one takes an ID.
ws = tempfile.mkdtemp(prefix="bgmcp-e2e-limits-")
p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "modeling"], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, text=True)
rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "0"}})
rpc("notifications/initialized", notify=True)

# Exercise the complete UTF-8 bridge line (single-digit IDs here), including the newline.
tool("reset_scene")
tool("add_primitive", kind="cube", name="Keep")
kept = {"Keep"}
for size in (1_048_575, 1_048_576, 1_048_577):
    args = {"name": "Nø", "vertices": [[-10000, -10000, -10000]] * 45586}
    wire = json.dumps({"id": 1, "op": "mesh_from_data", "args": args}, separators=(",", ":"), ensure_ascii=False)
    args["name"] += "x" * (size - len(wire.encode()) - 1)
    result = tool("mesh_from_data", ok=size <= 1_048_576, **args)
    if size <= 1_048_576:
        assert data(result)["verts"] == 45586
        kept.add(args["name"])
    else:
        assert "1 MiB" in result["content"][0]["text"]
    assert {o["name"] for o in data(tool("list_objects"))["objects"]} == kept

# Escaped names bring the import reply to the same boundaries (two-digit IDs).
# Even when the reply is too large, the scene must retain the cube AND the import.
for size in (None, 1_048_575, 1_048_576, 1_048_577):
    tool("reset_scene")
    tool("add_primitive", kind="cube", name="HandEdit")
    count = 12 if size is None else 8000
    tiles = [f"Tile{i:04}" + "é" * 20 for i in range(count)]
    if size is not None:
        wire = json.dumps({"id": 10, "ok": True, "result": {"imported": tiles}}, separators=(",", ":"))
        for i in range(size - len(wire.encode()) - 1):
            tiles[i] += "x"
    with open(os.path.join(ws, "tiles.gltf"), "w") as f:
        json.dump({"asset": {"version": "2.0"}, "nodes": [{"name": name} for name in tiles],
                   "scenes": [{"nodes": list(range(count))}], "scene": 0}, f)
    reply = tool("import_model", path="tiles.gltf", ok=size != 1_048_577)
    if size == 1_048_577:
        assert "1 MiB" in reply["content"][0]["text"] and "Inspect" in reply["content"][0]["text"]
    else:
        assert data(reply)["imported"] == tiles
    page = data(tool("list_objects"))
    found = [o["name"] for o in page["objects"]]
    if count == 12:
        # A small scene is one page. Twelve names that differ only in their number are said to be easy to mix up.
        assert set(page) == {"objects", "look_alikes", "look_alikes_note"} and page["look_alikes"] == [", ".join(tiles[:4]) + " and 8 more"], page
    else:
        assert len(found) == 100
        for offset in range(100, 8001, 500):
            assert page["next_offset"] == offset
            page = data(tool("list_objects", offset=offset, limit=500))
            found.extend(o["name"] for o in page["objects"])
        assert page.get("next_offset") is None
    assert sorted(found) == sorted(tiles + ["HandEdit"])
    assert data(tool("blender_status"))["objects"] == count + 1
tool("list_objects", ok=False, offset=-1)
tool("list_objects", ok=False, limit=0)
tool("list_objects", ok=False, limit=501)
p.stdin.close()
assert p.wait(timeout=60) == 0
print("E2E PASS")
