"""Footage whose truth is known, filmed by the server itself.

Used by tests/footage.py (no model needed) and bench/cutouts.py (a real
segmentation model). Each shot is rendered twice: once as footage, once as the
subject alone with everything else held out, so the true edge of the subject,
including what passes in front of it, is known to a fraction of a pixel. The
subject's true place and turning are the keyframes themselves.
Standard library only.
"""
import hashlib, json, math, random, struct, subprocess, zlib
from pathlib import Path


class Server:
    def __init__(self, exe, ws, *more):
        self.ws, self.n = Path(ws), 0
        self.p = subprocess.Popen([exe, "serve", "--workspace", str(ws), "--toolsets", "all", *more], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def raw(self, tool, args):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": "tools/call", "params": {"name": tool, "arguments": args}}) + "\n")
        self.p.stdin.flush()
        while True:
            m = json.loads(self.p.stdout.readline())
            if m.get("id") == self.n:
                break
        text = m["result"]["content"][0]["text"]
        assert "Blender restarted" not in text and "Blender closed" not in text, f"{tool} {args}: {text[:300]}"
        return not m["result"]["isError"], text

    def __call__(self, tool, /, **args):
        ok, text = self.raw(tool, args)
        assert ok, f"{tool} {str(args)[:300]}: {text}"
        return json.JSONDecoder().raw_decode(text)[0] if text.startswith("{") else text

    def refused(self, tool, /, because="", **args):
        ok, text = self.raw(tool, args)
        assert not ok, f"{tool} {args} should have been refused"
        assert because in text, f"{tool}: wanted {because!r} in {text!r}"
        return text

    def close(self):
        self.p.stdin.close()
        self.p.wait(60)


def paint(T, name, a, b, scale, seed=0.0):
    """A blotchy material: plenty for a tracker to hold on to, stuck to the object."""
    T("node_graph", tree=f"materials/{name}", create=True, clear=True, nodes=[
        {"name": "At", "type": "ShaderNodeTexCoord"},
        {"name": "Cells", "type": "ShaderNodeTexVoronoi", "inputs": {"Scale": scale}},
        {"name": "Move", "type": "ShaderNodeVectorMath", "props": {"operation": "ADD"}, "inputs": {"1": [seed, seed * 0.7, seed * 0.3]}},
        {"name": "Ramp", "type": "ShaderNodeMix", "props": {"data_type": "RGBA"}, "inputs": {"6": [*a, 1], "7": [*b, 1]}},
        {"name": "Skin", "type": "ShaderNodeBsdfPrincipled", "inputs": {"Roughness": 0.8}},
        {"name": "Out", "type": "ShaderNodeOutputMaterial"}],
        links=[{"from": ["At", "Object"], "to": ["Move", 0]}, {"from": ["Move", 0], "to": ["Cells", "Vector"]}, {"from": ["Cells", "Color"], "to": ["Ramp", 0]},
               {"from": ["Ramp", 2], "to": ["Skin", "Base Color"]}, {"from": ["Skin", 0], "to": ["Out", 0]}])


def wear(T, obj, mat):
    T("set_props", target=f"objects/{obj}", props={"active_material": {"ref": f"materials/{mat}"}})


# name: subject path as (frame, location, rotation), camera path, what passes in front
SHOTS = {
    # A locked camera. The crate comes closer, crosses the frame and turns 50 degrees.
    "locked": {"subject": "crate", "frames": 40, "keys": [(1, (-1.3, 3.0, 0.1), (10, 5, -15)), (40, (1.0, 1.6, 0.35), (22, 12, 35))],
               "camera": [(1, (0, -5, 0.6))]},
    # The camera moves too, so its own motion has to be taken away first.
    "moving": {"subject": "crate", "frames": 40, "keys": [(1, (-0.9, 2.2, 0.0), (5, 0, 20)), (40, (1.1, 2.8, 0.5), (15, 20, -20))],
               "camera": [(1, (-1.1, -5, 0.4)), (40, (1.2, -4.6, 1.0))]},
    # A head turns behind a pole, with a twin standing in the back and the shutter open.
    "crossing": {"subject": "head", "frames": 40, "keys": [(1, (-1.7, 1.5, 0.0), (0, 0, -30)), (40, (1.7, 1.2, 0.2), (8, 0, 40))],
                 "camera": [(1, (0, -5, 0.4))], "pole": True, "twin": True, "shutter": 0.5},
}


def film(T, shot, size=(480, 270), samples=8, engine="cycles", frames=None):
    """Render the shot's footage to <shot>/f_#### and its true cut-out to <shot>/true_####. Returns its settings.

    frames makes the same move shorter or longer."""
    s = dict(SHOTS[shot])
    if frames:
        s = {**s, "frames": frames, **{k: [(1 + (f - 1) * (frames - 1) / (s["frames"] - 1), *rest) for f, *rest in s[k]] for k in ("keys", "camera")}}
    if (T.ws / shot / f"true_{s['frames']:04d}.png").exists():
        return s
    T("reset_scene")
    rnd = random.Random(4)
    paint(T, "Wall", (0.05, 0.12, 0.2), (0.75, 0.7, 0.6), 2.2)
    paint(T, "Boxes", (0.1, 0.25, 0.1), (0.7, 0.75, 0.4), 5, 3.1)
    paint(T, "Subject", (0.35, 0.02, 0.01), (1.0, 0.65, 0.25), 6, 1.7)
    T("add_primitive", kind="plane", name="Back", size=30, location=[0, 9, 0], rotation_deg=[90, 0, 0])
    T("add_primitive", kind="plane", name="Floor", size=30, location=[0, 0, -1.6])
    wear(T, "Back", "Wall"), wear(T, "Floor", "Wall")
    others = ["Back", "Floor"]
    for i in range(12):
        T("add_primitive", kind="cube", name=f"B{i}", size=rnd.uniform(0.5, 1.1), location=[rnd.uniform(-4.5, 4.5), rnd.uniform(4.5, 8), rnd.uniform(-1.3, 2.6)], rotation_deg=[rnd.uniform(0, 80) for _ in range(3)])
        wear(T, f"B{i}", "Boxes")
        others.append(f"B{i}")
    if s["subject"] == "crate":
        T("add_primitive", kind="cube", name="Subject", size=1.3)
        T("add_modifier", name="Subject", kind="bevel", width=0.12, segments=3, apply=True)
    else:
        T("add_primitive", kind="monkey", name="Subject", size=1.5)
        T("add_modifier", name="Subject", kind="subdivision", levels=2, apply=True)
        T("shade", name="Subject", mode="smooth")
    wear(T, "Subject", "Subject")
    if s.get("pole"):
        T("add_primitive", kind="cylinder", name="Pole", size=0.35, location=[0.1, -0.6, 0], scale=[1, 1, 14])
        wear(T, "Pole", "Boxes")
        others.append("Pole")
    if s.get("twin"):
        T("add_primitive", kind="monkey", name="Twin", size=1.3, location=[1.9, 3.8, 0.9], rotation_deg=[0, 0, -20])
        T("add_modifier", name="Twin", kind="subdivision", levels=2, apply=True)
        wear(T, "Twin", "Subject")
        others.append("Twin")
    T("add_light", kind="sun", name="Sun", energy=3, rotation_deg=[40, 15, 20])
    T("set_world", color=[0.6, 0.7, 0.8], strength=0.7)
    T("set_camera", location=list(s["camera"][0][1]), target=[0, 4, 0.2], lens_mm=35)
    for name, keys in (("Subject", [(f, {"location": list(a), "rotation_deg": list(r)}) for f, a, r in s["keys"]]),
                       ("Camera", [(f, {"location": list(a)}) for f, a in s["camera"]])):
        for f, where in keys:
            T("keyframe", name=name, frame=round(f), interpolation="LINEAR", **where)
    T("render_settings", motion_blur=s.get("shutter", False))
    look = dict(format="png", start=1, end=s["frames"], engine=engine, samples=samples, width=size[0], height=size[1])
    if not (T.ws / shot / f"f_{s['frames']:04d}.png").exists():
        T("render_animation", frames=f"{shot}/f_", **look)
    # The truth: the subject glows pure white, everything else is a hole, so brightness is cover.
    for o in others:
        T("set_props", target=f"objects/{o}", props={"is_holdout": True})
    T("node_graph", tree="materials/White", create=True, clear=True, nodes=[{"name": "Glow", "type": "ShaderNodeEmission"}, {"name": "Out", "type": "ShaderNodeOutputMaterial"}],
      links=[{"from": ["Glow", 0], "to": ["Out", 0]}])
    wear(T, "Subject", "White")
    T("set_world", color=[0, 0, 0], strength=0)
    T("render", output=f"{shot}/look.png", look="standard", engine="workbench", width=16, height=16)  # sets the colour view
    T("render_animation", frames=f"{shot}/true_", **{**look, "samples": 16})
    return s


def rotation(deg):
    """Blender's XYZ Euler angles as a 3x3 matrix."""
    x, y, z = (math.radians(d) for d in deg)
    cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
    return [[cy * cz, sx * sy * cz - cx * sz, cx * sy * cz + sx * sz], [cy * sz, sx * sy * sz + cx * cz, cx * sy * sz - sx * cz], [-sy, sx * cy, cx * cy]]


def true_pose(s, frame):
    """Where the subject of a filmed shot really is: (3x3 turning, place)."""
    (f0, a0, r0), (f1, a1, r1) = s["keys"]
    t = (frame - f0) / (f1 - f0)
    return rotation([p + (q - p) * t for p, q in zip(r0, r1)]), [p + (q - p) * t for p, q in zip(a0, a1)]


def cover(byte):
    """A brightness in a truth picture as a share of the pixel covered, 0 to 1."""
    v = byte / 255
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def png(path):
    """An 8 or 16 bit PNG as (width, height, channels, list of rows of 0-255 or 0-65535 numbers)."""
    raw, at, body = Path(path).read_bytes(), 8, b""
    while at < len(raw):
        size, kind = struct.unpack(">I4s", raw[at:at + 8])
        if kind == b"IHDR":
            w, h, depth, color = struct.unpack(">IIBB", raw[at + 8:at + 18])
        elif kind == b"IDAT":
            body += raw[at + 8:at + 8 + size]
        at += size + 12
    ch, wide = {0: 1, 2: 3, 4: 2, 6: 4}[color], depth // 8
    data, step, stride = zlib.decompress(body), ch * wide, w * ch * wide
    last, rows = bytearray(stride), []
    for y in range(h):
        f, line = data[y * (stride + 1)], bytearray(data[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        if f == 1:
            for i in range(step, stride):
                line[i] = (line[i] + line[i - step]) & 255
        elif f == 2:
            line = bytearray((a + b) & 255 for a, b in zip(line, last))
        elif f:
            for i in range(stride):
                a, b, c = (line[i - step] if i >= step else 0), last[i], (last[i - step] if i >= step else 0)
                if f == 3:
                    add = (a + b) // 2
                else:
                    q = a + b - c
                    pa, pb, pc = abs(q - a), abs(q - b), abs(q - c)
                    add = a if pa <= pb and pa <= pc else b if pb <= pc else c
                line[i] = (line[i] + add) & 255
        last = line
        rows.append(struct.unpack(f">{w * ch}H", bytes(line)) if wide == 2 else bytes(line))
    return w, h, ch, rows


def truth(T, shot, frame):
    """How much of each pixel the subject really covers, 0 to 1, as rows from the top."""
    _w, _h, ch, rows = png(T.ws / shot / f"true_{frame:04d}.png")
    table = [cover(i) for i in range(256)]
    return [[table[v] for v in r[::ch]] for r in rows]


def overlap(a, b):
    """The area two cut-outs share, as a part of the area either covers."""
    both = either = 0
    for r, q in zip(a, b):
        for u, v in zip(r, q):
            both += u > 0.5 and v > 0.5
            either += u > 0.5 or v > 0.5
    return both / max(1, either)


def miss(a, b):
    """The mean difference of two cut-outs."""
    return sum(abs(u - v) for r, q in zip(a, b) for u, v in zip(r, q)) / (len(a) * len(a[0]))


def write_gray(path, w, h, rows):
    """An 8-bit grey PNG from rows of bytes."""
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + bytes(r) for r in rows), 1)) + chunk(b"IEND", b""))


def stand_in(T, name, shot, spoil=None):
    """Do a cutout job without a model: hand back the true mattes, through the same files the helper writes.

    spoil(frame, rows) may change a matte's rows of 0-255 before it is written."""
    folder = T.ws / "cutouts" / name
    job = json.loads((folder / "job.json").read_text())
    rows, table = [], bytes(round(255 * cover(i)) for i in range(256))
    for i in range(len(job["frames"])):
        f = job["first_frame"] + i
        w, h, ch, pic = png(T.ws / shot / f"true_{f:04d}.png")
        gray = [r[::ch].translate(table) for r in pic]
        gray = spoil(f, gray) if spoil else gray
        file = folder / f"matte_{f:04d}.png"
        write_gray(file, w, h, gray)
        rows.append({"frame": f, "file": file.name, "sha256": hashlib.sha256(file.read_bytes()).hexdigest()})
    (folder / "result.json").write_text(json.dumps({"schema": job["schema"], "job": job["id"], "model": "stand-in", "seconds": 0, "frames": rows}))


if __name__ == "__main__":
    import os, sys
    T = Server(sys.argv[1], sys.argv[2], "--no-resume")
    for name in sys.argv[3:] or SHOTS:
        film(T, name, tuple(int(v) for v in os.environ.get("SIZE", "480x270").split("x")))
    T.close()
