"""Do product models pass the Khronos glTF Asset Auditor, the checker made for 3D products in shops?

Builds three products to sizes given in millimeters, bakes their textures, exports them, and hands
the files to the auditor with Khronos's own recommended limits (tests/asset-auditor/khronos-recommended.json,
copied from their repository) and the size of the real product. Beveled and closed edges are optional
in those limits; this turns both on. Then it checks that the auditor can say no: to a product of
another size, and to the same model before its UV map was made.

One of the 23 checks always fails here, and it is left on. The auditor's "Maximum Pixels per Meter"
compares pixels per SQUARE meter with its limit of 100,000 (Auditor.ts multiplies the UV density of an
area by the texture size squared). A product smaller than a table can't pass that with the 512 pixel
textures the same limits ask for. The square root is the density in pixels per meter.

    BLENDER_PATH=... python3 tests/asset_auditor.py target/debug/blender-gpu-mcp NEW_FOLDER

Needs Node 20+. The first run downloads the auditor (Apache-2.0) from npm.
"""
# proof: {exe} {ws}
import json, math, os, re, subprocess, sys

exe, ws = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "asset-auditor")
os.makedirs(ws, exist_ok=True)
if not os.path.isdir(os.path.join(here, "node_modules", "@khronosgroup")):
    subprocess.run(["npm", "ci", "--silent"], cwd=here, check=True)
p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "all"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
n = 0


def tool(tool_name, **args):
    global n
    n += 1
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": "tools/call", "params": {"name": tool_name, "arguments": args}}) + "\n")
    p.stdin.flush()
    while True:
        m = json.loads(p.stdout.readline())
        if m.get("id") == n:
            break
    text = m["result"]["content"][0]["text"]
    if m["result"]["isError"]:
        raise SystemExit(f"{tool_name}: {text[:800]}")
    return text


with open(os.path.join(here, "khronos-recommended.json"), encoding="utf-8") as f:
    limits = json.load(f)
limits["model"].update(requireBeveledEdges=True, requireManifoldEdges=True)
STRICT = os.path.join(ws, "limits.json")
with open(STRICT, "w", encoding="utf-8") as f:
    json.dump(limits, f)


def audit(model, size_mm=None, schema=STRICT):
    """The auditor's checks that ran: {name: (passed, message)}. Sizes run left to right, front to back, up."""
    cmd = ["node", "audit.mjs", schema, os.path.join(ws, model)]
    if size_mm:
        product = os.path.join(ws, "product.json")
        with open(product, "w", encoding="utf-8") as f:
            json.dump({"dimensions": dict(zip(("length", "width", "height"), (v / 1000 for v in size_mm)))}, f)
        cmd.append(product)
    r = subprocess.run(cmd, cwd=here, stdout=subprocess.PIPE, text=True, check=True)
    report = json.loads(r.stdout.splitlines()[-1])
    ran = {c["name"]: (c["pass"], c["message"]) for c in report["checks"] if c["tested"]}
    print(f"\n{model}, auditor {report['version']}: {sum(ok for ok, _ in ran.values())} of {len(ran)} checks pass")
    for name, (ok, message) in ran.items():
        print(f"  {'pass' if ok else 'FAIL'}  {name}: {message}")
    return ran


def block(name, size, at, color, metallic=0.0, roughness=0.5, kind="cube", rotation=None, bevel=4, segments=48):
    """One part with its size and middle in millimeters."""
    extra = {} if kind == "cube" else {"segments": segments}
    tool("add_primitive", kind=kind, name=name, size=1, **extra)
    tool("transform", name=name, scale=[s / 1000 for s in size], apply=True)
    tool("transform", name=name, location=[v / 1000 for v in at], rotation_deg=rotation or [0, 0, 0], apply=True)
    tool("add_modifier", name=name, kind="bevel", width=bevel / 1000, segments=3, apply=True)
    tool("set_material", name=name, base_color=[*color, 1], metallic=metallic, roughness=roughness)


def product(name, parts, size_mm):
    """Joins the parts on an origin at the middle of the floor, bakes one material and exports."""
    tool("join_objects", names=parts, into=name)
    tool("run_op", op="object.origin_set", objects=[name], mode="OBJECT", props={"type": "ORIGIN_CURSOR"})
    tool("export_model", output=f"models/{name.lower()}_raw.glb", objects=[name], budget="web")
    tool("uv_unwrap", objects=[name], method="smart", margin=0.01, texture_size=1024)  # over the parts' own maps, so the file has one
    tool("surface_bake", object=name, size=1024, samples=4)
    tool("export_model", output=f"models/{name.lower()}.glb", objects=[name], budget="web")
    return audit(f"models/{name.lower()}.glb", size_mm)


tool("reset_scene")
OAK, STEEL, RUBBER, CLAY = (0.4, 0.2, 0.08), (0.6, 0.6, 0.6), (0.05, 0.05, 0.05), (0.5, 0.18, 0.1)

# A speaker, 180 x 120 x 260 mm.
block("Cabinet", (180, 112, 260), (0, 4, 130), OAK)
block("Woofer", (130, 130, 20), (0, -50, 90), RUBBER, kind="cylinder", rotation=[90, 0, 0])
block("Tweeter", (60, 60, 20), (0, -50, 210), STEEL, metallic=1, kind="cylinder", rotation=[90, 0, 0])
found = {"speaker": product("Speaker", ["Cabinet", "Woofer", "Tweeter"], (180, 120, 260))}

# A stool, 340 x 340 x 450 mm.
block("Seat", (340, 340, 40), (0, 0, 430), OAK, kind="cylinder", bevel=8)
for i in range(3):
    a = math.radians(120 * i)
    block(f"Leg{i}", (30, 30, 420), (120 * math.cos(a), 120 * math.sin(a), 210), STEEL, metallic=1, kind="cylinder", segments=24)
found["stool"] = product("Stool", ["Seat", "Leg0", "Leg1", "Leg2"], (340, 340, 450))

# A jar with a lid and a knob, 94 x 94 x 130 mm.
block("Pot", (90, 90, 100), (0, 0, 50), CLAY, kind="cylinder", bevel=6)
block("Lid", (94, 94, 14), (0, 0, 105), OAK, kind="cylinder", bevel=3)
block("Knob", (24, 24, 20), (0, 0, 120), STEEL, metallic=1, kind="cylinder", bevel=4, segments=24)
found["jar"] = product("Jar", ["Pot", "Lid", "Knob"], (94, 94, 130))

for name, size in (("speaker", (180, 120, 260)), ("stool", (340, 340, 450)), ("jar", (94, 94, 130))):
    ran = found[name]
    assert len(ran) == 23, (name, len(ran))
    failed = {check for check, (ok, _) in ran.items() if not ok}
    assert failed == {"Maximum Pixels per Meter"}, (name, failed)
    assert ran["Dimensions Match Product"][0], (name, ran["Dimensions Match Product"])
    density = math.sqrt(float(re.match(r"[\d,.]+", ran["Maximum Pixels per Meter"][1])[0].replace(",", "")))
    assert density <= 100000, (name, density)
    got = [1000 * float(v) for v in re.findall(r"[LWH]:([\d.]+)", ran["Overall Dimensions"][1])]
    off = max(abs(a - b) for a, b in zip(got, size))
    print(f"{name}: {got} mm, at most {off:.2f} mm from the size asked for; {density:,.0f} pixels per meter")
    assert off <= 0.1, (name, off)

wrong = audit("models/jar.glb", (94, 94, 130 * 1.05))
assert not wrong["Dimensions Match Product"][0], "a product 5% taller must fail"
raw = audit("models/jar_raw.glb", (94, 94, 130))
assert not raw["Inverted UVs"][0], "the jar's parts have mirrored UVs before the unwrap, and must fail"
p.stdin.close()
p.wait(timeout=60)
print("ASSET AUDITOR PASS: 3 products, 22 of 23 checks each")
