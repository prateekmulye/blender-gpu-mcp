"""End-to-end for the micro toolset, through the MCP server.

    BLENDER_PATH=... python3 tests/micro_e2e.py target/debug/blender-gpu-mcp OUT_DIR

Calls every micro tool the way a client would, checks that wrong requests are
refused, that a microscope picture renders, that an animation plays, and that
GLB exports carry the colours and the dividing cells.
What the shapes and motions claim is measured in tests/micro.py.
Uses only the standard library.
"""
# proof: {exe} {ws}
import json, os, struct, subprocess, sys

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "micro"], stdin=subprocess.PIPE,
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
    """The JSON part and the binary part of a GLB, after checking its header."""
    data = open(os.path.join(ws, path), "rb").read()
    magic, version, size = struct.unpack("<4sII", data[:12])
    assert (magic, version, size) == (b"glTF", 2, len(data)), path
    length, kind = struct.unpack("<I4s", data[12:20])
    assert kind == b"JSON", path
    return json.loads(data[20:20 + length]), data[28 + length:]


def mean_colours(path):
    """The average linear vertex colour of every primitive of a GLB."""
    doc, blob = glb(path)
    out = []
    for prim in (q for m in doc["meshes"] for q in m["primitives"]):
        a = doc["accessors"][prim["attributes"]["COLOR_0"]]
        view = doc["bufferViews"][a["bufferView"]]
        kind, size, top = {5126: ("f", 4, 1), 5123: ("H", 2, 65535), 5121: ("B", 1, 255)}[a["componentType"]]
        start, step = view.get("byteOffset", 0) + a.get("byteOffset", 0), view.get("byteStride", int(a["type"][3]) * size)
        rows = [struct.unpack_from("<3" + kind, blob, start + i * step) for i in range(a["count"])]
        out.append([sum(r[c] for r in rows) / len(rows) / top for c in range(3)])
    return out


rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "micro", "version": "0"}})
rpc("notifications/initialized", notify=True)
listed = {t["name"] for t in rpc("tools/list")["result"]["tools"]}
micro = {"micro_stage", "cell_new", "tissue_new", "cell_divide", "virus_new", "dna_new", "crystal_new", "crystal_lattice", "snowflake_new",
         "fibre_new", "branch_new", "pattern_grow", "micro_grow", "micro_swarm", "micro_zoom", "micro_info"}
assert micro <= listed, micro - listed

# Wrong requests are refused, whether the schema or Blender notices.
tool("reset_scene")
tool("micro_stage", ok=False, look="xray")
tool("cell_new", ok=False, name="x", kind="dragon")
tool("cell_new", ok=False, name="x", script="import os")
tool("tissue_new", ok=False, name="x", count=1_000_000)
tool("cell_divide", ok=False, name="x", generations=6, frames=[1, 20])
tool("virus_new", ok=False, name="x", h=0, k=0)
tool("dna_new", ok=False, name="x", sequence="HELLO")
tool("crystal_new", ok=False, name="x")
tool("crystal_lattice", ok=False, name="x", cells=[40, 40, 40])
tool("snowflake_new", ok=False, name="x", vapour=2)
tool("fibre_new", ok=False, name="x", kind="weave", plies=2)
tool("branch_new", ok=False, name="x", size_um=100, trunk_um=90)
tool("pattern_grow", ok=False, name="x", stages=3)
tool("micro_grow", ok=False, object="missing")
tool("micro_swarm", ok=False, object="missing", name="x")
tool("micro_zoom", ok=False, from_um=5, to_um=5)
tool("micro_info", ok=False, path="/etc/passwd")
assert tool("micro_info")["objects"] == [], "a refused call left something behind"

# A cell under four microscopes.
tool("micro_stage", field_um=30)
tool("cell_new", name="Cell", kind="animal", cutaway=True)
sizes = {}
for look in ("cinematic", "sem", "fluorescence", "brightfield"):
    assert tool("micro_stage", field_um=30, look=look)["look"] == look
    tool("render", output=f"{look}.png", width=160, height=160, samples=8)
    sizes[look] = open(os.path.join(ws, f"{look}.png"), "rb").read()
assert len(set(sizes.values())) == 4 and min(map(len, sizes.values())) > 3000, "every look draws its own picture"

# Everything else, each in its own scene and scale, exported as a client would.
exports = {}
for call, field, args in (
        ("tissue_new", 60, {"shape": "ball", "count": 20}), ("virus_new", 0.05, {"kind": "capsid", "h": 1, "k": 1}), ("dna_new", 0.005, {"sequence": "GATTACA"}),
        ("crystal_new", 80, {"mineral": "garnet"}), ("crystal_lattice", 0.003, {"structure": "halite", "cells": [2, 2, 2]}), ("snowflake_new", 2500, {"resolution": 40}),
        ("fibre_new", 2000, {"kind": "weave", "threads": [5, 5]}), ("branch_new", 2500, {"kind": "vessel", "density": 80}), ("pattern_grow", 250, {"pattern": "spots", "resolution": 60, "steps": 1500})):
    tool("reset_scene")
    tool("micro_stage", field_um=field)
    r = tool(call, name="Thing", **args)
    size = max(r["size_um"]) if "size_um" in r else max(r["size_nm"]) / 1000
    assert field * 0.3 < size < field * 1.6, (call, size, field)
    tool("export_model", output=f"{call}.glb", objects=["Thing"])
    exports[call] = mean_colours(f"{call}.glb")
r, g, b = exports["crystal_new"][0]
assert r > 4 * g and r > 3 * b, f"a garnet leaves as a red GLB, got {exports['crystal_new']}"
r, g, b = exports["branch_new"][0]
assert r > 3 * g, "a vessel leaves as a red GLB"
for call, colours in exports.items():
    assert all(max(c) > 0.01 and c != [1, 1, 1] for c in colours), (call, colours)

# Growth, a crowd of red cells in a vessel, and a zoom, in one timeline.
tool("reset_scene")
tool("set_timeline", frame_start=1, frame_end=48)
tool("micro_stage", field_um=150)
tool("crystal_new", name="Druse", mineral="quartz", count=12, size_um=40)
assert tool("micro_grow", object="Druse", ease="slow_end")["frames"] == [1, 48]
tool("cell_new", name="Red", kind="red_blood", location=[0, 0, -30])
assert tool("micro_swarm", object="Red", name="Blood", motion="flow", count=40, region_um=[120, 40, 40])["count"] == 40
z = tool("micro_zoom", from_um=400, to_um=40, object="Druse")
assert abs(z["zoom_per_frame"] ** 47 - 10) < 0.1
info = tool("micro_info")
assert info["swarms"] == {"Blood": 40} and {o["name"] for o in info["objects"]} == {"Druse", "Red"}

# A dividing embryo keeps its motion in a GLB: morph targets and the cells that appear.
tool("reset_scene")
tool("micro_stage", field_um=250)
r = tool("cell_divide", name="Embryo", generations=2, frames=[1, 48], chromosomes=0)
assert r["final_cells"] == 4
names = [o["name"] for o in tool("list_objects")["objects"] if o["name"].startswith("Embryo")]
tool("export_model", output="embryo.glb", objects=names, animations=True)
doc, blob = glb("embryo.glb")
paths = {c["target"]["path"] for a in doc["animations"] for c in a["channels"]}
assert {"weights", "translation", "scale"} <= paths, paths
assert all(q.get("targets") for m in doc["meshes"] for q in m["primitives"])
# Played in an engine, the parents leave as their daughters appear, and every clip has the same length so they loop together.
def track(channel, sampler, end):
    acc = doc["accessors"][sampler[end]]
    view = doc["bufferViews"][acc["bufferView"]]
    width = {"SCALAR": 1, "VEC3": 3}[acc["type"]]
    at = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    flat = struct.unpack_from(f"<{width * acc['count']}f", blob, at)
    return [flat[i:i + width] for i in range(0, len(flat), width)]


sizes, lengths = {}, set()
for clip in doc["animations"]:
    lengths.add(max(track(c, clip["samplers"][c["sampler"]], "input")[-1][0] for c in clip["channels"]))
    for c in clip["channels"]:
        if c["target"]["path"] == "scale":
            s = clip["samplers"][c["sampler"]]
            sizes[doc["nodes"][c["target"]["node"]]["name"]] = [(t[0], v[0]) for t, v in zip(track(c, s, "input"), track(c, s, "output"))]
assert len(sizes) == 6 and len(lengths) == 1, (sizes, lengths)
for when in (0, 0.5, 0.9, 1.1, 1.5, 1.9):
    seen = sum([v for t, v in keys if t <= when + 1e-6][-1] for keys in sizes.values())
    assert abs(seen - (2 if when < 1 else 4)) < 1e-3, f"{seen} cells at {when} s"

p.stdin.close()
p.wait(timeout=30)
print("micro e2e passed")
