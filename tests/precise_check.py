"""Precision toolset, end to end with Blender: parts built in the server land in the
scene as watertight meshes, re-placing replaces (keeping materials), a batch mixes
precision and Blender tools, and the server-side build is timed against the same
part built with Blender booleans.

    BLENDER_PATH=... python3 tests/precise_check.py target/debug/blender-gpu-mcp OUT_DIR
(In containers BLENDER_PATH can be tests/fake-blender.sh with BPY_PYTHON set.)
Standard library only.
"""
# proof: {exe} {ws}
import json, os, shutil, subprocess, sys, tempfile, time


def _safe_out(p):
    """Refuse to wipe anything but a fresh folder under the temp dir."""
    p = os.path.realpath(p)
    tmp = os.path.realpath(tempfile.gettempdir())
    ok = p.startswith(tmp + os.sep) or p.startswith("/tmp/") or p.startswith("/private/tmp/")
    if not ok or p in (tmp, "/tmp", "/private/tmp"):
        sys.exit(f"refusing to use {p!r}: pass a new folder under {tmp}")
    return p


exe, ws = sys.argv[1], _safe_out(sys.argv[2])
shutil.rmtree(ws, ignore_errors=True)
os.makedirs(ws)
p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "precision,modeling"],
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
n = 0


def rpc(method, params):
    global n
    n += 1
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params}) + "\n")
    p.stdin.flush()
    while True:
        r = json.loads(p.stdout.readline())
        if r.get("id") == n:
            return r


def call(tool, args, ok=True):
    t = time.perf_counter()
    r = rpc("tools/call", {"name": tool, "arguments": args})["result"]
    ms = (time.perf_counter() - t) * 1000
    text = r["content"][0]["text"]
    if ok and r.get("isError"):
        sys.exit(f"PRECISE FAIL: {tool} {args}: {text}")
    return r, text, ms


def check(cond, msg):
    if not cond:
        sys.exit(f"PRECISE FAIL: {msg}")


rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "precise-check", "version": "0"}})
FLANGE = ("flange = box(4, 2, 0.4) | cut(cyl(0.5, 1)) | "
          "cut(cyl(0.25, 1), at=[(1.4,0.5,0),(-1.4,0.5,0),(1.4,-0.5,0),(-1.4,-0.5,0)])")

# 1. Server-side build: no Blender needed, instant preview inline.
r, text, warm = call("precise_model", {"code": FLANGE, "preview": True, "size": 128})
check(any(c["type"] == "image" for c in r["content"]), "no preview image")
check("WT=ok" in text, text)
times = []
for _ in range(5):
    call("precise_tx", {"action": "reset"})
    times.append(call("precise_model", {"code": FLANGE})[2])
precise_ms = sorted(times)[2]

# The facts and the files the server gives without Blender.
text = call("precise_inspect", {"part": "flange"})[1]
check(text.count("bore axis") == 5 and "vol=2.576" in text, text)
check(call("precise_inspect", {"part": "nothing"}, ok=False)[0]["isError"], "a missing part was described")
for kind, start in (("step", b"ISO-10303-21"), ("glb", b"glTF"), ("3mf", b"PK")):
    call("precise_export", {"output": f"models/flange.{kind}", "part": "flange"})
    check(open(os.path.join(ws, f"models/flange.{kind}"), "rb").read(12).startswith(start), f"not a {kind} file")
check(call("precise_export", {"output": "../flange.step"}, ok=False)[0]["isError"], "wrote outside the workspace")

# 2. Place in Blender and check what Blender sees.
r, text, _ = call("precise_place", {})
placed = json.loads(text)["placed"][0]
check(placed["name"] == "flange" and placed["watertight"], text)
info = json.loads(call("mesh_info", {"object": "flange"})[1])
check(info["watertight"] and info["non_manifold_edges"] == 0 and info["normals_outward"], info)
check(abs(info["bounds_max"][0] - 2) < 1e-6 and abs(info["bounds_min"][2] + 0.2) < 1e-6, info)

# 3. Edit and re-place: one object, new geometry, material kept.
call("set_material", {"name": "flange", "material": "Steel", "base_color": [0.6, 0.6, 0.65, 1], "metallic": 1})
call("precise_model", {"code": "flange = flange | cut(cyl(0.1, 1, at=(0, 0.8, 0)))", "place": True})
info2 = json.loads(call("mesh_info", {"object": "flange"})[1])
check(info2["faces"] > info["faces"] and info2["watertight"], info2)
check(info2["materials"] == ["Steel"], info2)
scene = call("list_objects", {})[1]
check(scene.count('"flange') == 1, scene)

# 4. Batch mixing both worlds, then a game export of the placed part.
r, text, _ = call("batch", {"steps": [
    {"tool": "precise_model", "args": {"code": "nut = cyl(1.0, 0.8, segs=6) | bevel(outer_rim, 0.1) | cut(cyl(0.5, 1))"}},
    {"tool": "precise_place", "args": {"parts": ["nut"], "collection": "Hardware"}},
    {"tool": "export_model", "args": {"output": "models/nut.glb", "objects": ["nut"]}},
]})
check(not r.get("isError") and os.path.getsize(os.path.join(ws, "models/nut.glb")) > 1000, text)

# 5. The same flange with Blender booleans, for the timing line.
call("reset_scene", {})
steps = [{"tool": "add_primitive", "args": {"kind": "cube", "name": "b", "scale": [2, 1, 0.2]}},
         {"tool": "transform", "args": {"name": "b", "apply": True}},
         {"tool": "add_primitive", "args": {"kind": "cylinder", "name": "c", "scale": [0.5, 0.5, 0.5]}},
         {"tool": "boolean", "args": {"object": "b", "cutter": "c"}}]
for x, y in [(1.4, 0.5), (-1.4, 0.5), (1.4, -0.5), (-1.4, -0.5)]:
    steps += [{"tool": "add_primitive", "args": {"kind": "cylinder", "name": "h", "location": [x, y, 0], "scale": [0.25, 0.25, 0.5]}},
              {"tool": "boolean", "args": {"object": "b", "cutter": "h"}}]
r, text, blender_ms = call("batch", {"steps": steps}, ok=False)
check(not r.get("isError"), text)
check(precise_ms < blender_ms, (precise_ms, blender_ms))

# 6. The same script gives the same file, byte for byte.
exports = []
for i in range(2):
    call("precise_tx", {"action": "reset"})
    call("precise_model", {"code": FLANGE})
    call("precise_export", {"output": f"models/same{i}.glb", "part": "flange"})
    exports.append(open(os.path.join(ws, f"models/same{i}.glb"), "rb").read())
check(exports[0] == exports[1], "two runs of one script differ")
p.stdin.close()
p.wait(60)
print(f"PRECISE PASS (flange: precision {precise_ms:.1f} ms vs Blender booleans {blender_ms:.0f} ms"
      f"{'' if not r.get('isError') else ', Blender batch errored: ' + text[:120]})")
