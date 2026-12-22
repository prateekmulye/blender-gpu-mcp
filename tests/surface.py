"""End-to-end for the surface toolset in real Blender: every claim is measured in pixels.

    BLENDER_PATH=... python3 tests/surface.py target/debug/blender-gpu-mcp OUT_DIR [materials|paint]

materials: bakes reproduce known values, masks land where they should, growth
and evolution animate, the GLB carries every map. paint: pictures of a known
solid pattern are projected back and compared from cameras that were never
used, plus occlusion, exposure matching, fill, moved objects and refusals. No
image model runs here: the pictures are renders with a known right answer.
Uses only the standard library.
"""
# proof: {exe} {ws}
import json, math, os, random, struct, subprocess, sys, zlib

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
part = sys.argv[3] if len(sys.argv) > 3 else "all"
os.makedirs(ws, exist_ok=True)
p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "all"], stdin=subprocess.PIPE,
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


def tool(tool_name, ok=True, says=None, **args):
    r = rpc("tools/call", {"name": tool_name, "arguments": args})["result"]
    text = r["content"][0]["text"]
    if r["isError"] == ok:
        raise SystemExit(f"{tool_name}: expected {'success' if ok else 'error'}, got: {text[:800]}")
    if says and says not in text:
        raise SystemExit(f"{tool_name}: error should mention {says!r}: {text[:400]}")
    print(f"{'ok ' if ok else 'err'} {tool_name}: {text.splitlines()[0][:150]}", flush=True)
    return json.loads(text) if ok else text


# ------------------------------------------------------------- PNG and measures

def read_png(rel):
    """8-bit RGB(A) or 16-bit gray/RGB PNG as rows of 0-1 tuples, top row first."""
    b = open(os.path.join(ws, rel), "rb").read()
    pos, data = 8, b""
    while pos < len(b):
        size, kind = struct.unpack(">I4s", b[pos:pos + 8])
        if kind == b"IHDR":
            w, h, depth, color = struct.unpack(">IIBB", b[pos + 8:pos + 18])
        elif kind == b"IDAT":
            data += b[pos + 8:pos + 8 + size]
        pos += 12 + size
    ch = {0: 1, 2: 3, 6: 4}[color]
    bpp = ch * depth // 8
    raw, stride, prev, rows, at = zlib.decompress(data), w * bpp, bytearray(w * bpp), [], 0
    for _ in range(h):
        f, line = raw[at], bytearray(raw[at + 1:at + 1 + stride])
        at += 1 + stride
        for i in range(stride if f else 0):
            a, u, c = line[i - bpp] if i >= bpp else 0, prev[i], prev[i - bpp] if i >= bpp else 0
            if f == 4:
                q = a + u - c
                pa, pb, pc = abs(q - a), abs(q - u), abs(q - c)
                add = a if pa <= pb and pa <= pc else u if pb <= pc else c
            else:
                add = (a, u, (a + u) // 2)[f - 1]
            line[i] = (line[i] + add) & 255
        prev = line
        v = [x / 255 for x in line] if depth == 8 else [x / 65535 for x in struct.unpack(f">{w * ch}H", bytes(line))]
        rows.append([tuple(v[i:i + ch]) for i in range(0, len(v), ch)])
    return rows


def write_png(rel, rows):
    h, w = len(rows), len(rows[0])
    raw = b"".join(b"\0" + bytes(max(0, min(255, round(c * 255))) for px in r for c in px[:3]) for r in rows)
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    os.makedirs(os.path.dirname(os.path.join(ws, rel)), exist_ok=True)
    with open(os.path.join(ws, rel), "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def psnr(a, b, mask):
    """Over pixels at least 3 px inside the mask, so outline antialiasing does not count."""
    err = count = 0
    h, w = len(a), len(a[0])
    for y in range(3, h - 3):
        for x in range(3, w - 3):
            if all(mask[y + dy][x + dx][0] > 0.99 for dy, dx in ((0, 0), (3, 0), (-3, 0), (0, 3), (0, -3))):
                err += sum((i - j) ** 2 for i, j in zip(a[y][x], b[y][x])) / 3
                count += 1
    assert count > 500, count
    return 99.0 if err == 0 else -10 * math.log10(err / count)


def share(rows, test):
    px = [c for r in rows for c in r]
    return sum(map(test, px)) / len(px)


def srgb(c):
    return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def near(a, b, tol=0.012):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def views(obj, name, rig, *controls, size=256):
    tool("surface_views", object=obj, name=name, views=rig, size=size, controls=list(controls), sheet=False)
    return [{c: read_png(f"surface/{name}/view_{k:02d}_{c}.png") for c in controls} for k in range(1, len(rig) + 1)]


rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "surface", "version": "0"}})
rpc("notifications/initialized", notify=True)

RED, BLUE = [0.8, 0.02, 0.02], [0.02, 0.05, 0.8]


def flat(color, **k):
    return {"preset": "plain", "color": color, "color_b": color, **k}


def is_red(c):
    return c[0] > 0.5 and c[2] < 0.3


def materials():
    tool("reset_scene")
    tool("add_primitive", kind="cube", name="Box", size=2)
    before = tool("describe", target="scene/render")["values"]

    # A bake reproduces the numbers that went in, to about one 8-bit step.
    tool("surface_material", objects=["Box"], material="Known",
         layers=[flat([0.2, 0.5, 0.05], roughness=0.37, metallic=0.6, emission=[1, 0.5, 0], emission_strength=4)])
    r = tool("surface_bake", object="Box", name="known", size=128, unwrap=True, apply=False,
             maps=["base_color", "orm", "normal", "emission"])
    mid = lambda t: sorted(c for row in read_png(r["textures"][t]) for c in row)[128 * 64]
    assert near(mid("base_color"), [srgb(0.2), srgb(0.5), srgb(0.05)], 0.005), mid("base_color")
    orm = read_png(r["textures"]["orm"])
    assert share(orm, lambda c: near(c, [1, 0.37, 0.6], 0.01)) > 0.95, orm[64][64]
    assert near(mid("normal"), [0.5, 0.5, 1.0], 0.01), mid("normal")
    assert r["emission_strength"] == 4 and near(mid("emission"), [1, srgb(0.5), 0]), (r, mid("emission"))

    # amount runs from nothing to everything, for every rule that needs no extra data.
    for by in ("noise", "edges", "cavity", "up", "low"):
        got = []
        for amount in (0, 1):
            tool("surface_material", objects=["Box"], material="Known",
                 layers=[flat(BLUE), flat(RED, mask={"by": by, "amount": amount})])
            b = tool("surface_bake", object="Box", name="amount", size=64, uv="Surface Bake", apply=False, maps=["base_color"], samples=4)
            got.append(share(read_png(b["textures"]["base_color"]), is_red))
        assert got == [0, 1], (by, got)

    # Rules land where they say: snow on top only, wear at the outside edges only.
    top, front = [0, 89], [0, 0]
    tool("surface_material", objects=["Box"], material="Known", layers=[flat(BLUE), flat(RED, mask={"by": "up", "breakup": 0})])
    a = views("Box", "up", [top, front], "current")
    assert is_red(a[0]["current"][128][128]) and not any(is_red(c) for r in a[1]["current"] for c in r)
    tool("surface_material", objects=["Box"], material="Known",
         layers=[flat(BLUE), flat(RED, mask={"by": "edges", "size": 0.1, "breakup": 0})])
    v = views("Box", "edges", [front], "current", "mask")[0]
    row = [c for c, m in zip(v["current"][128], v["mask"][128]) if m[0] > 0.99]
    assert is_red(row[1]) and is_red(row[-2]) and not any(map(is_red, row[len(row) // 5:-len(row) // 5])), row[::8]
    # Dirt sits in an inside corner and wear does not: an L of two blocks, seen square to its tread.
    # The tread runs from the step's inside corner to its own outside edge.
    tool("add_primitive", kind="cube", name="Step", size=1, scale=[2, 1, 1])
    tool("add_primitive", kind="cube", name="Riser", size=1, location=[-0.5, 0, 0.75], scale=[1, 1, 1])
    tool("boolean", object="Step", cutter="Riser", operation="union")
    ends = {}
    for by in ("cavity", "edges"):
        tool("surface_material", objects=["Step"], material="Corner",
             layers=[flat(BLUE), flat(RED, mask={"by": by, "size": 0.08, "breakup": 0})])
        v = views("Step", by, [top], "current", "mask")[0]
        row = [c for c, m in zip(v["current"][128], v["mask"][128]) if m[0] > 0.99]
        # The riser hides the left half from above (it is nearer, so a little more than half).
        n = len(row)
        ends[by] = [any(map(is_red, row[n // 2 - n // 20:n // 2 + n // 10])), any(map(is_red, row[-n // 20:]))]
    print("inside corner, outside edge:", ends)
    assert ends["cavity"] == [True, False], ends
    assert ends["edges"][1], ends
    tool("delete_object", name="Step")

    # Growth and evolution are animated.
    tool("set_timeline", frame_start=1, frame_end=25, fps=24)
    tool("surface_material", objects=["Box"], material="Known", layers=[
        flat(BLUE), flat(RED, mask={"by": "noise", "size": 0.5, "grow": {"frames": [1, 25], "from": 0.1, "to": 0.9}})])
    grown = []
    for f in (1, 13, 25):
        tool("set_props", target="scene", props={"frame_current": f})
        grown.append(share(views("Box", "grow", [front], "current")[0]["current"], is_red))
    assert grown[0] < 0.1 and grown[0] < grown[1] < grown[2] and grown[2] > 0.3, grown
    tool("surface_material", objects=["Box"], material="Known",
         layers=[{"pattern": "noise", "color": BLUE, "color_b": RED, "size": 0.5, "evolve": 1}])
    pic = []
    for f in (1, 2, 25):
        tool("set_props", target="scene", props={"frame_current": f})
        v = views("Box", "evolve", [front], "current", "mask")[0]
        pic.append(v["current"])
    small, big = psnr(pic[0], pic[1], v["mask"]), psnr(pic[0], pic[2], v["mask"])
    assert small > big + 6 and big < 25, (small, big)  # a little per frame, a lot over a second
    tool("set_props", target="scene", props={"frame_current": 1})

    # micro really adds detail below the pattern's own size.
    fine = []
    for micro in (0, 1):
        tool("surface_material", objects=["Box"], material="Known",
             layers=[{"preset": "concrete", "size": 1.0, "micro": micro}])
        b = tool("surface_bake", object="Box", name="micro", size=256, uv="Surface Bake", apply=False, maps=["height"], samples=4)
        h = [[c[0] for c in r] for r in read_png(b["textures"]["height"])][40:120]
        fine.append(sum(abs(r[x] - r[x + 1]) for r in h for x in range(40, 120)) * (b["height_range_m"][1] - b["height_range_m"][0]))
    assert fine[1] > 1.5 * fine[0], fine

    # A layered material looks the same after it is baked, and the GLB carries every map.
    tool("add_primitive", kind="torus", name="Ring", size=2, segments=48)
    layers = [{"preset": "wood", "size": 0.3}, {"preset": "rust", "size": 0.2, "mask": {"by": "noise", "size": 0.6}},
              {"preset": "lava", "size": 0.8, "mask": {"by": "up", "amount": 0.3}}]
    tool("surface_material", objects=["Ring"], material="Mix", layers=layers)
    look = [[30, 40]]
    a = views("Ring", "mix", look, "current", "mask")[0]
    b = tool("surface_bake", object="Ring", name="ring", size=1024, unwrap=True, samples=4, maps=["base_color", "orm", "normal", "emission"])
    c = views("Ring", "mix", look, "current")[0]
    same = psnr(a["current"], c["current"], a["mask"])
    print(f"baked against procedural: {same:.1f} dB")
    assert same > 28, same
    out = tool("export_model", output="models/ring.glb", objects=["Ring"], budget="desktop")["asset"]
    raw = open(os.path.join(ws, "models/ring.glb"), "rb").read()
    doc = json.loads(raw[20:20 + struct.unpack("<I", raw[12:16])[0]])
    m = doc["materials"][0]
    pbr = m["pbrMetallicRoughness"]
    assert {"baseColorTexture", "metallicRoughnessTexture"} <= set(pbr) and {"normalTexture", "occlusionTexture", "emissiveTexture"} <= set(m), m
    assert out["stats"]["textures"], out

    # Detail and materials move from one mesh to another.
    tool("add_primitive", kind="uv_sphere", name="High", size=2, segments=64)
    tool("shade", name="High", mode="smooth")
    tool("surface_material", objects=["High"], material="Red", layers=[flat(RED)])
    tool("add_primitive", kind="ico_sphere", name="Low", size=2)
    b = tool("surface_bake", object="Low", from_object="High", name="low", size=128, unwrap=True, cage_extrusion=0.2, samples=4)
    assert share(read_png(b["textures"]["base_color"]), is_red) > 0.95

    # Refusals leave the scene alone.
    tool("mesh_from_data", name="Fold", vertices=[[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1]], faces=[[0, 1, 2, 3], [0, 1, 5, 4]])
    tool("surface_material", objects=["Fold"], material="Red", layers=[flat(RED)])
    tool("uv_unwrap", objects=["Fold"], method="cube", pack=False)
    tool("surface_material", ok=False, says="takes no mask", objects=["Box"], material="Known", layers=[flat(RED, mask={"by": "up"})])
    tool("surface_material", ok=False, says="not a known argument", objects=["Box"], material="Known", layers=[{"preset": "steel", "shine": 1}])
    tool("surface_material", ok=False, says="relative", objects=["Box"], material="Known", layers=[{"image": "../secret.png"}])
    tool("surface_material", ok=False, says="no colour attribute", objects=["Box"], material="Known",
         layers=[flat(RED), flat(BLUE, mask={"by": "attribute", "attribute": "Nope"})])
    tool("surface_bake", ok=False, says="apply needs", object="Box", maps=["base_color"])
    tool("surface_bake", ok=False, says="overlaps itself", object="Fold")
    tool("node_graph", tree="materials/Glow", create=True, clear=True,
         nodes=[{"name": "E", "type": "ShaderNodeEmission"}, {"name": "Out", "type": "ShaderNodeOutputMaterial"}],
         links=[{"from": ["E", "Emission"], "to": ["Out", "Surface"]}])
    tool("set_props", target="objects/Fold", props={"active_material": {"ref": "materials/Glow"}})
    tool("surface_bake", ok=False, says="Principled", object="Fold", unwrap=True)
    after = tool("describe", target="scene/render")["values"]
    changed = {k for k in before if before[k] != after[k]} - {"fps", "frame_start"}
    assert not changed, changed

    # Tiling: a picture with a lamp gradient becomes seamless.
    rng = random.Random(3)
    dots = [(rng.random() * 160, rng.random() * 160, rng.uniform(4, 11), rng.random()) for _ in range(260)]
    img = [[0.0] * 160 for _ in range(160)]
    for x, y, rad, v in dots:
        for j in range(max(0, int(y - rad)), min(160, int(y + rad) + 1)):
            for i in range(max(0, int(x - rad)), min(160, int(x + rad) + 1)):
                if (i - x) ** 2 + (j - y) ** 2 < rad * rad:
                    img[j][i] = v
    write_png("in/swatch.png", [[(v * (0.3 + 0.7 * i / 160),) * 3 for i, v in enumerate(r)] for r in img])
    t = tool("surface_tile", image="in/swatch.png", name="swatch", size=256, tile_m=0.5)
    assert t["seam_before"] > 1.5 and t["seamless"], t
    tool("surface_material", objects=["Box"], material="Known", layers=[t["layer"]])
    tool("surface_tile", ok=False, image="in/none.png", name="swatch")


def paint():
    size = 256
    tool("reset_scene")
    tool("add_primitive", kind="monkey", name="Head", size=2)
    tool("add_modifier", name="Head", kind="subdivision", levels=1, apply=True)
    # The right answer: a solid pattern through space, so any camera can check any texel.
    truth = [{"pattern": "noise", "size": 0.5, "color": [0.7, 0.1, 0.05], "color_b": [0.05, 0.3, 0.6]}]
    tool("surface_material", objects=["Head"], material="Truth", layers=truth)
    unused = [[40, 25], [215, -15]]  # cameras between the ones that paint
    want = views("Head", "unused", unused, "current", "mask", size=size)
    pack = tool("surface_views", object="Head", name="head", views="box6", size=512, controls=["current", "depth", "mask"])
    assert pack["sheet_grid"] == [3, 2] and len(pack["views"]) == 6 and pack["views"][1]["words"] == "right side view", pack
    os.makedirs(os.path.join(ws, "gen"), exist_ok=True)
    for k in range(1, 7):
        os.replace(os.path.join(ws, f"surface/head/view_{k:02d}_current.png"), os.path.join(ws, f"gen/head_{k}.png"))
    os.replace(os.path.join(ws, "surface/head/sheet_current.png"), os.path.join(ws, "gen/head_sheet.png"))
    pics = [{"view": k, "path": f"gen/head_{k}.png"} for k in range(1, 7)]
    tool("surface_project", ok=False, says="either images or sheet", pack="head")
    tool("surface_project", ok=False, says="nothing to fill", pack="head", images=pics, mode="fill")

    # Move and turn the object first: the paint must stick to it, not to the world.
    tool("transform", name="Head", location=[3, -2, 1], rotation_deg=[20, 0, 70])
    r = tool("surface_project", pack="head", images=pics, size=1024, unwrap=True)
    assert r["painted"] > 0.85, r
    tool("transform", name="Head", location=[0, 0, 0], rotation_deg=[0, 0, 0])
    got = views("Head", "unused", unused, "current", size=size)
    held = [psnr(a["current"], b["current"], a["mask"]) for a, b in zip(want, got)]
    print("unused cameras:", [round(x, 1) for x in held], "dB")
    assert min(held) > 26, held
    c = tool("surface_check", pack="head")
    assert c["pass"] and min(v["psnr"] for v in c["views"]) > 30, c
    s = tool("surface_project", pack="head", sheet="gen/head_sheet.png", size=1024)
    assert abs(s["painted"] - r["painted"]) < 0.002, (s, r)
    assert tool("surface_check", pack="head")["pass"]

    # Negative control: the wrong pictures must fail the check.
    swapped = [{"view": k, "path": f"gen/head_{k % 6 + 1}.png"} for k in range(1, 7)]
    tool("surface_project", pack="head", images=swapped, size=512)
    assert not tool("surface_check", pack="head")["pass"]

    # One picture at 60% brightness: matching must bring the views back together.
    dark = [[tuple(srgb(0.6 * (((c + 0.055) / 1.055) ** 2.4 if c > 0.04045 else c / 12.92)) for c in px) for px in row] for row in read_png("gen/head_1.png")]
    write_png("gen/head_dark.png", dark)
    mixed = [{"view": 1, "path": "gen/head_dark.png"}, *pics[1:]]
    d = tool("surface_project", pack="head", images=mixed, size=512)["view_difference"]
    assert d["after_match"] < d["before_match"] * 0.45, d
    raw = tool("surface_project", pack="head", images=mixed, size=512, color_match=0)["view_difference"]
    assert raw["after_match"] == raw["before_match"], raw

    # Refusals: wrong shape of picture, escape, edited source, edited mesh.
    write_png("gen/wide.png", [[(0.5, 0.5, 0.5)] * 200 for _ in range(100)])
    tool("surface_project", ok=False, says="square", pack="head", images=[{"view": 1, "path": "gen/wide.png"}])
    tool("surface_project", ok=False, says="aspect", pack="head", sheet="gen/head_1.png")
    tool("surface_project", ok=False, says="relative", pack="head", images=[{"view": 1, "path": "../x.png"}])
    tool("surface_project", ok=False, says="twice", pack="head", images=[pics[0], pics[0]])
    write_png("gen/head_dark.png", [[(0, 0, 0)] * 64 for _ in range(64)])
    tool("surface_check", ok=False, says="has changed", pack="head")
    tool("add_modifier", name="Head", kind="subdivision", levels=1)
    tool("surface_project", ok=False, says="changed shape", pack="head", images=pics)

    # A subdivided mesh keeps its shape through an unwrap (float noise is not an edit).
    tool("add_primitive", kind="monkey", name="Idol", size=2)
    tool("add_modifier", name="Idol", kind="subdivision", levels=2)
    tool("surface_material", objects=["Idol"], material="Grain", layers=[{"preset": "marble", "size": 0.5}])
    tool("surface_views", object="Idol", name="idol", views="ring4", size=256, controls=["current"])
    os.replace(os.path.join(ws, "surface/idol/sheet_current.png"), os.path.join(ws, "gen/idol.png"))
    tool("surface_project", pack="idol", sheet="gen/idol.png", size=512, unwrap=True)
    assert tool("surface_check", pack="idol")["pass"]
    tool("delete_object", name="Idol")

    # Occlusion: a red ball hangs in front of a blue plate. Painted from the front only, the plate
    # behind the ball must not turn red.
    tool("add_primitive", kind="cube", name="Plate", size=2, scale=[1, 0.05, 1])
    tool("add_primitive", kind="uv_sphere", name="Ball", size=0.7, location=[0, -1.2, 0])
    tool("surface_material", objects=["Plate"], material="Blue", layers=[flat(BLUE)])
    tool("surface_material", objects=["Ball"], material="Red", layers=[flat(RED)])
    tool("join_objects", names=["Plate", "Ball"], into="Both")
    tool("surface_views", object="Both", name="both", views=[[0, 0], [90, 0], [180, 0], [270, 0], [0, 90], [0, -90]], size=512,
         controls=["current"], sheet=False)
    for k in range(1, 7):
        os.replace(os.path.join(ws, f"surface/both/view_{k:02d}_current.png"), os.path.join(ws, f"gen/both_{k}.png"))
    r = tool("surface_project", pack="both", images=[{"view": 1, "path": "gen/both_1.png"}], size=1024, unwrap=True)
    assert 0.1 < r["painted"] < 0.7 and "note" in r, r
    v = views("Both", "both_side", [[50, 0]], "current")[0]["current"]
    # From 50 degrees the ball is off to the side, so these pixels include the patch of
    # plate it was hiding. No picture saw it, so it takes its neighbours' blue, never the ball's red.
    patch = [c for row in v[80:176] for c in row[136:200]]
    assert all(c[2] > 0.5 and c[0] < 0.4 for c in patch), patch[0]
    assert share(v, is_red) > 0.01, "the ball should be in this view, painted red"
    first = read_png("surface/both/base_color.png")
    done = read_png("surface/both/coverage.png")
    bad = share([[(a, b) for a, b in zip(x, y)] for x, y in zip(first, done)],
                lambda t: t[1][0] > 0.5 and not (near(t[0], [srgb(c) for c in RED], 0.06) or near(t[0], [srgb(c) for c in BLUE], 0.06)))
    assert bad < 0.004, bad  # no mixed colours: the picture never bled across the outline

    # Fill: paint the rest, and keep what was there exactly.
    tool("surface_views", object="Both", name="both", size=512, controls=["current", "missing"], sheet=False)
    miss = share(read_png("surface/both/view_03_missing.png"), lambda c: c[0] > 0.5)
    assert miss > 0.2 and share(read_png("surface/both/view_01_missing.png"), lambda c: c[0] > 0.5) < 0.03, miss
    f = tool("surface_project", pack="both", images=[{"view": k, "path": f"gen/both_{k}.png"} for k in range(2, 7)], mode="fill")
    assert f["painted"] > r["painted"] + 0.25 and f["newly_painted"] > 0.25, f
    second = read_png("surface/both/base_color.png")
    moved = share([[(a, b, c) for a, b, c in zip(x, y, z)] for x, y, z in zip(first, second, done)],
                  lambda t: t[2][0] > 0.5 and not near(t[0], t[1], 0.005))
    assert moved < 0.004, moved
    assert tool("surface_check", pack="both")["pass"]

    # The painted colour can go under an existing material, and bake with it.
    tool("surface_material", objects=["Both"], material="Shell", layers=[{"preset": "steel", "roughness": 0.2}])
    tool("surface_project", pack="both", images=[{"view": k, "path": f"gen/both_{k}.png"} for k in range(1, 7)], keep_material=True, size=512)
    b = tool("surface_bake", object="Both", size=256, samples=4)
    orm = read_png(b["textures"]["orm"])
    assert share(orm, lambda c: c[2] > 0.95) > 0.9 and share(read_png(b["textures"]["base_color"]), is_red) > 0.05, b


if part in ("all", "materials"):
    materials()
if part in ("all", "paint"):
    paint()
p.stdin.close()
p.wait(timeout=60)
print(f"surface e2e passed ({part})")
