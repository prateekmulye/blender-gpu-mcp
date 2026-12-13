"""Make the README images with real tool calls over MCP stdio, and log every call.

    BLENDER_PATH=... python3 tests/showcase.py target/release/blender-gpu-mcp WORKSPACE
Writes renders into WORKSPACE/showcase/ and WORKSPACE/showcase/calls.jsonl (one line per
call: tool, request bytes, reply bytes, seconds). Standard library only.
"""
import json, os, subprocess, sys, time

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(os.path.join(ws, "showcase"), exist_ok=True)
log = open(os.path.join(ws, "showcase", "calls.jsonl"), "a" if os.environ.get("SHOWCASE_ONLY") else "w")
p = subprocess.Popen([exe, "serve", "--workspace", ws], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
seq = 0
scene = "setup"
ONLY = set(filter(None, os.environ.get("SHOWCASE_ONLY", "").split(",")))


def want(s):
    return not ONLY or s in ONLY


def rpc(method, params=None, notify=False):
    global seq
    msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if not notify:
        seq += 1
        msg["id"] = seq
    line = json.dumps(msg)
    p.stdin.write(line + "\n")
    p.stdin.flush()
    if notify:
        return None, len(line), 0
    while True:
        reply = p.stdout.readline()
        m = json.loads(reply)
        if "id" in m:
            return m, len(line), len(reply)


DRAFT = os.environ.get("SHOWCASE_DRAFT") == "1"


def tool(tool_name, **args):
    name = tool_name
    if DRAFT and name == "render_animation":
        return {}
    if DRAFT and name == "render":
        args.update(width=args["width"] // 2, height=args["height"] // 2, samples=max(1, args.get("samples", 8) // 4))
    t = time.time()
    m, sent, got = rpc("tools/call", {"name": name, "arguments": args})
    r = m["result"]
    text = r["content"][0]["text"]
    log.write(json.dumps({"scene": scene, "tool": name, "sent": sent, "got": got, "s": round(time.time() - t, 2)}) + "\n")
    log.flush()
    if r["isError"]:
        raise SystemExit(f"{name} failed: {text[:400]}")
    print(f"{scene:10} {name:18} {text.splitlines()[0][:100]}")
    return json.loads(text) if text.startswith("{") else text


rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "showcase", "version": "0"}})
rpc("notifications/initialized", notify=True)
core_list, _, core_bytes = rpc("tools/list")
tool("toolsets", enable=["grease_pencil", "sculpt", "advanced", "animation", "modeling", "uv", "render", "vfx", "tracking", "video"])
all_list, _, all_bytes = rpc("tools/list")
print(f"tools/list: {len(core_list['result']['tools'])} tools {core_bytes} B by default, "
      f"{len(all_list['result']['tools'])} tools {all_bytes} B with every toolset")
log.write(json.dumps({"scene": "tools_list", "default_tools": len(core_list["result"]["tools"]), "default_bytes": core_bytes,
                      "all_tools": len(all_list["result"]["tools"]), "all_bytes": all_bytes}) + "\n")

# ---- 1. Product shot: model, materials, light rig, sky, depth of field, compositor, Cycles
def scene_product():
    global scene
    scene = "product"
    tool("reset_scene")
    tool("batch", steps=[
        {"tool": "add_primitive", "args": {"kind": "plane", "name": "Floor", "size": 20}},
        {"tool": "set_material", "args": {"name": "Floor", "base_color": [0.55, 0.52, 0.5, 1], "roughness": 0.35}},
        {"tool": "add_primitive", "args": {"kind": "cube", "name": "Crate", "size": 1, "location": [0, 0, 0.5]}},
        {"tool": "add_modifier", "args": {"name": "Crate", "kind": "bevel", "width": 0.05, "segments": 4}},
        {"tool": "set_material", "args": {"name": "Crate", "base_color": [0.4, 0.15, 0.035, 1], "roughness": 0.55}},
        {"tool": "add_primitive", "args": {"kind": "ico_sphere", "name": "Gem", "size": 0.42, "location": [0, 0, 1.45]}},
        {"tool": "set_material", "args": {"name": "Gem", "base_color": [0.25, 0.7, 1, 1], "emission_color": [0.2, 0.6, 1, 1],
                                          "emission_strength": 2.5, "transmission": 0.6, "roughness": 0.05}},
        {"tool": "add_primitive", "args": {"kind": "cylinder", "name": "Barrel", "size": 0.8, "location": [1.4, 0.9, 0.4]}},
        {"tool": "add_modifier", "args": {"name": "Barrel", "kind": "bevel", "width": 0.03, "segments": 3}},
        {"tool": "set_material", "args": {"name": "Barrel", "base_color": [0.15, 0.32, 0.22, 1], "metallic": 0.6, "roughness": 0.35}},
        {"tool": "set_camera", "args": {"location": [4.2, -4.4, 2.4], "target": [0.3, 0.2, 0.75]}},
    ])
    tool("light_rig", preset="three_point", target="Crate", kelvin=5200)
    tool("world_sky", kind="sky", sun_elevation_deg=25)
    tool("render_settings", contrast="high")
    tool("camera_lens", lens_mm=60, dof={"focus_object": "Crate", "fstop": 4})
    tool("compositor", effects=[{"effect": "glare", "type": "bloom", "threshold": 0.9, "strength": 0.3}, {"effect": "vignette", "strength": 0.35}])
    tool("render", output="showcase/product.png", engine="cycles", samples=48, width=1280, height=720)
    tool("compositor", effects=[])
    tool("turntable", target="Crate", frames=48)
    tool("render_animation", video="showcase/turntable.mp4", start=1, end=48, engine="eevee", samples=8, width=480, height=270)

# ---- 2. 3D to sprites: an 8-direction atlas for an isometric game
def scene_sprites():
    global scene
    scene = "sprites"
    tool("render_sprites", output="showcase/crate_8dir.png", objects=["Crate", "Gem"], directions=8, elevation_deg=30,
         frame_size=96, samples=8, animation="spin", frame_start=1, frame_end=48, frame_step=8)
    tool("export_model", output="showcase/crate.glb", objects=["Crate", "Gem"], budget="phone", collider="convex")

# ---- 3. Physics: crates fall onto a floor while a cloth banner drapes, baked to keyframes for engines
def scene_physics():
    global scene
    scene = "physics"
    tool("reset_scene")
    steps = [{"tool": "add_primitive", "args": {"kind": "plane", "name": "Ground", "size": 14}},
             {"tool": "set_material", "args": {"name": "Ground", "base_color": [0.5, 0.5, 0.52, 1], "roughness": 0.5}}]
    for i in range(8):
        steps.append({"tool": "add_primitive", "args": {"kind": "cube", "name": f"Box{i}", "size": 0.5,
                                                         "location": [(i % 3) * 0.35 - 0.35, (i // 3) * 0.3 - 0.3, 1.5 + i * 0.6],
                                                         "rotation_deg": [i * 17, i * 29, i * 11]}})
        steps.append({"tool": "set_material", "args": {"name": f"Box{i}", "base_color": [0.9 - i * 0.08, 0.35 + i * 0.05, 0.15 + i * 0.09, 1]}})
    steps.append({"tool": "set_camera", "args": {"location": [6.5, -7.5, 3.6], "target": [-0.4, 0.4, 1.1]}})
    tool("batch", steps=steps)
    tool("rigid_body", objects=[f"Box{i}" for i in range(8)], mass=1, bounce=0.3, frames=[1, 60])
    tool("rigid_body", objects=["Ground"], type="passive", shape="mesh")
    tool("add_primitive", kind="cube", name="Pedestal", size=1, location=[-2.2, 1.2, 0.5])
    tool("set_material", name="Pedestal", base_color=[0.08, 0.1, 0.16, 1], roughness=0.4)
    tool("collision", objects=["Ground", "Pedestal"], friction=5)
    tool("add_primitive", kind="plane", name="Banner", size=2.2, location=[-2.2, 1.2, 2.4], rotation_deg=[0, 0, 20])
    tool("mesh_edit", object="Banner", steps=[{"op": "select", "by": "all"}, {"op": "subdivide", "cuts": 20}])
    tool("set_material", name="Banner", base_color=[0.6, 0.03, 0.06, 1], roughness=0.8)
    tool("cloth", object="Banner", preset="silk")
    tool("light_rig", preset="studio", target="Ground")
    tool("world_sky", kind="gradient", top=[0.15, 0.2, 0.32], bottom=[0.55, 0.58, 0.62])
    tool("bake_physics", frames=[1, 60])
    tool("sim_to_keys", objects=[f"Box{i}" for i in range(8)] + ["Banner"], frames=[1, 60], step=2)
    tool("render_animation", video="showcase/physics.mp4", start=1, end=60, engine="eevee", samples=8, width=480, height=270)
    tool("export_model", output="showcase/physics.glb", objects=[f"Box{i}" for i in range(8)] + ["Banner"], budget="web")

# ---- 4. Grease Pencil: flat 2D drawing with exact colors
def scene_2d():
    global scene
    scene = "2d"
    tool("reset_scene")
    tool("gp_new", name="Poster", color=[0.03, 0.03, 0.08])
    tool("gp_material", object="Poster", material="Sun", color=[0.55, 0.25, 0], fill_color=[1, 0.78, 0.1])
    tool("gp_material", object="Poster", material="Hill", color=[0.05, 0.2, 0.1], fill_color=[0.2, 0.6, 0.3])
    tool("gp_material", object="Poster", material="Sky", color=[0.3, 0.5, 0.9], fill_color=[0.55, 0.78, 1])
    tool("gp_draw", object="Poster", layer="Back", frame=1, strokes=[
        {"shape": "rect", "center": [0, 0], "size": [4, 2.4], "material": "Sky", "radius": 0.005}])
    tool("gp_draw", object="Poster", layer="Mid", frame=1, strokes=[
        {"shape": "ellipse", "center": [0.9, 0.45], "size": [0.6, 0.6], "material": "Sun", "radius": 0.02},
        {"shape": "ellipse", "center": [-0.9, -1.2], "size": [2.6, 1.4], "material": "Hill", "radius": 0.02},
        {"shape": "ellipse", "center": [1.1, -1.35], "size": [2.4, 1.2], "material": "Hill", "radius": 0.02}])
    tool("gp_draw", object="Poster", layer="Lines", frame=1, strokes=[
        {"points": [[-1.6, 0.6], [-1.3, 0.75], [-1.0, 0.6]], "radii": [0.01, 0.03, 0.01]},
        {"points": [[-0.9, 0.85], [-0.65, 0.98], [-0.4, 0.85]], "radii": [0.01, 0.03, 0.01]},
        {"shape": "polygon", "center": [-0.9, -0.38], "size": [0.3, 0.3], "sides": 3, "radius": 0.02}])
    tool("gp_modifier", object="Poster", kind="noise", factor=0.25)
    tool("set_camera", location=[0, -6, 0], target=[0, 0, 0])
    tool("render", output="showcase/grease_pencil.png", engine="eevee", samples=8, width=960, height=576, look="standard")

# ---- 5. Sculpt: block out a creature head, add detail, make a low-poly game version
def scene_sculpt():
    global scene
    scene = "sculpt"
    tool("reset_scene")
    tool("add_primitive", kind="uv_sphere", name="Head", size=1)
    tool("sculpt_prepare", name="Head", method="voxel", voxel_size=0.025)
    tool("sculpt_stroke", name="Head", symmetry=["x"], strokes=[
        {"brush": "grab", "path": [[0, 0, 1]], "offset": [0, 0, 0.35], "radius": 0.45, "strength": 1},
        {"brush": "grab", "path": [[0, -1, -0.2]], "offset": [0, -0.35, -0.1], "radius": 0.4, "strength": 1},
        {"brush": "draw", "path": [[0.42, -0.82, 0.25], [0.48, -0.76, 0.4]], "radius": 0.2, "strength": 0.9},
        {"brush": "inflate", "path": [[0.35, -0.85, 0.15]], "radius": 0.15, "strength": 0.8},
        {"brush": "crease", "path": [[-0.35, -1.25, -0.35], [0, -1.32, -0.4], [0.35, -1.25, -0.35]], "radius": 0.07},
        {"brush": "grab", "path": [[0.6, 0, 0.75]], "offset": [0.25, 0, 0.45], "radius": 0.2, "strength": 1},
        {"brush": "smooth", "path": [[0, -1, 0.3]], "radius": 0.3, "strength": 0.3}])
    tool("sculpt_detail", name="Head", texture="voronoi", strength=0.015, scale=0.12)
    tool("sculpt_lowpoly", name="Head", into="HeadLow", triangles=1200)
    tool("transform", name="HeadLow", location=[2.6, 0, 0])
    tool("set_material", name="Head", base_color=[0.72, 0.5, 0.38, 1], roughness=0.5)
    tool("set_material", name="HeadLow", base_color=[0.72, 0.5, 0.38, 1], roughness=0.5)
    tool("set_camera", location=[3.2, -6.2, 1.6], target=[1.3, 0, 0.2])
    tool("light_rig", preset="three_point", target="Head")
    tool("world_sky", kind="gradient", top=[0.1, 0.12, 0.18], bottom=[0.03, 0.03, 0.04])
    tool("render_settings", contrast="high")
    tool("render", output="showcase/sculpt.png", engine="eevee", samples=16, width=1100, height=520)
    tool("export_model", output="showcase/head_low.glb", objects=["HeadLow"], budget="phone")

for s in ['product', 'sprites', 'physics', '2d', 'sculpt']:
    if want(s):
        globals()['scene_' + s]()

p.stdin.close()
p.wait(timeout=60)
print("showcase done")
