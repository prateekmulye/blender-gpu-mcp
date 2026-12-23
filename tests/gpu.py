"""Does Cycles render on this machine's GPU, and how fast?

    BLENDER_PATH=... python3 tests/gpu.py target/release/blender-gpu-mcp NEW_FOLDER

Renders the README's product scene at 1280x720 twice (the first render compiles shaders)
and the same scene once on the CPU, then checks which device did the work and that both pictures agree.
Without a GPU it checks that the server says so and still renders. Standard library only.
"""
# proof: {exe} {ws}
import json, os, struct, subprocess, sys, time, zlib

exe, ws = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "all"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
n = 0


def tool(name, **args):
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


def picture(path):
    """Rows of 8-bit samples from an unfiltered-by-us PNG."""
    d, at, idat = open(path, "rb").read(), 8, b""
    while at < len(d):
        size, kind = struct.unpack(">I4s", d[at:at + 8])
        body = d[at + 8:at + 8 + size]
        if kind == b"IHDR":
            w, h, depth, color = struct.unpack(">IIBB", body[:10])
        idat += body if kind == b"IDAT" else b""
        at += 12 + size
    bpp = {0: 1, 2: 3, 4: 2, 6: 4}[color] * depth // 8
    raw, stride, last, out = zlib.decompress(idat), w * bpp, bytearray(w * bpp), []
    for y in range(h):
        f, row = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for x in range(stride):
            a, b, c = row[x - bpp] if x >= bpp else 0, last[x], last[x - bpp] if x >= bpp else 0
            q = a + b - c
            pa, pb, pc = abs(q - a), abs(q - b), abs(q - c)
            row[x] = (row[x] + (0, a, b, (a + b) // 2, a if pa <= pb and pa <= pc else b if pb <= pc else c)[f]) & 255
        out.append(row)
        last = row
    return out


info = tool("gpu_info")
print("gpu_info:", json.dumps(info))
tool("reset_scene")
tool("batch", steps=[
    {"tool": "add_primitive", "args": {"kind": "plane", "name": "Floor", "size": 20}},
    {"tool": "add_primitive", "args": {"kind": "uv_sphere", "name": "Ball", "size": 2, "location": [0, 0, 1]}},
    {"tool": "shade", "args": {"name": "Ball", "mode": "smooth"}},
    {"tool": "set_material", "args": {"name": "Ball", "base_color": [0.9, 0.4, 0.1, 1], "metallic": 1, "roughness": 0.25}},
    {"tool": "set_camera", "args": {"location": [0, -7, 2.4], "target": [0, 0, 0.9]}},
])
tool("light_rig", preset="three_point", target="Ball")
tool("world_sky", kind="gradient", top=[0.1, 0.12, 0.18], bottom=[0.03, 0.03, 0.04])
samples = 128 if info["device"] == "GPU" else 4
seconds, used = [], None
for i in range(2):
    began = time.time()
    used = tool("render", output=f"renders/gpu{i}.png", engine="cycles", samples=samples, width=1280, height=720)["device"]
    seconds.append(round(time.time() - began, 1))
print(f"1280x720, {samples} samples: first {seconds[0]} s, then {seconds[1]} s on {json.dumps(used)}")
assert used["backend"] == info["backend"] and used["device"] == info["device"], (used, info)
if info["device"] == "GPU":
    backend, second = info["backend"], seconds[1]
    assert backend in ("METAL", "OPTIX", "CUDA", "HIP", "ONEAPI"), backend
    assert second < 60, seconds
    tool("render", output="renders/cpu.png", engine="cycles", samples=128, width=1280, height=720, device="cpu")
    a, b = picture(os.path.join(ws, "renders/gpu1.png")), picture(os.path.join(ws, "renders/cpu.png"))
    difference = sum(abs(x - y) for r, s in zip(a[::4], b[::4]) for x, y in zip(r, s)) / sum(len(r) for r in a[::4])
    assert difference < 3, f"the GPU picture differs from the CPU one by {difference:.2f} of 255 on average"
else:
    said = json.dumps(info).lower()
    assert "cpu" in said, info
p.stdin.close()
p.wait(timeout=60)
print("GPU PASS")
